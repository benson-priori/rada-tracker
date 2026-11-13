-- Route norms (0063): the worker's read of closed trips on a known route, its whole replace of a tenant's norms with
-- every check before anything is kept, the owner's read by route and time-of-day band, and the tenant fence.
select plan(56);

select tap.mk_user('staff', 'super') as sup \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_tenant('Norms A') as a \gset
select tap.mk_tenant('Norms B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as viewer_a \gset
select tap.mk_user('owner_user') as viewer_all \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'viewer_a', 'viewer', array['KRN 001A']);
select tap.mk_member(:'a', :'viewer_all', 'viewer');
select tap.mk_member(:'b', :'owner_b', 'owner');
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRN 001A') returning id as va1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRN 002A') returning id as va2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KRN 003B') returning id as vb \gset

create function pg_temp.trip(p_vehicle uuid, p_version integer, p_status text, p_close text, p_reasons text[],
                             p_route text, p_from timestamptz, p_stale boolean default false) returns uuid
language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, reasons, engine_version,
                            route_key, stale_close, distance_m, departure_odometer_m, arrival_odometer_m,
                            start_zone, end_zone, zone_set_version, operating_day)
    select v.tenant_id, v.id, p_status, p_from,
           case when p_status = 'live' then null else p_from + interval '40 minutes' end, p_close, p_reasons,
           p_version, p_route, p_stale, 5200, 100000, 105300, 'Town', 'Westlands', 2, core.operating_day(p_from)
    from fleet.vehicles v where v.id = p_vehicle
    returning id
$$;
select pg_temp.trip(:'va1', 2, 'done', 'arrived', '{}', 'town-westlands', now() - interval '3 days') as t1 \gset
select pg_temp.trip(:'va2', 2, 'short', 'timeout', '{timeout}', 'town-westlands', now() - interval '3 days') as t2 \gset
select pg_temp.trip(:'va1', 3, 'done', 'stale', '{}', 'westlands-town', now() - interval '2 days', true) as t3 \gset
select pg_temp.trip(:'va2', 2, 'live', null, '{}', 'westlands-town', now() - interval '1 hour');
select pg_temp.trip(:'va2', 1, 'done', 'arrived', '{}', 'town-westlands', now() - interval '1 day');
select pg_temp.trip(:'va2', 2, 'done', 'arrived', '{}', null, now() - interval '25 hours');
select pg_temp.trip(:'vb', 2, 'done', 'arrived', '{}', 'town-westlands', now() - interval '1 day');
select pg_temp.trip(:'va2', 2, 'done', 'arrived', '{}', 'town-westlands', now() - interval '40 days');

select is((select array_agg(t.id order by t.started_at, t.id)
           from trips.route_norm_trips(:'a', now() - interval '28 days', now(), null, null, 1000) t),
          (select array_agg(x order by s, x) from (values (:'t1'::uuid, now() - interval '3 days'),
                                                          (:'t2'::uuid, now() - interval '3 days'),
                                                          (:'t3'::uuid, now() - interval '2 days')) v(x, s)),
          'the worker reads the tenant''s closed engine 2 and 3 trips with a route key in the span, by start and id');
select is((select row(t.route_key, t.status, t.close_reason, t.stale_close, t.distance_m, t.departure_odometer_m,
                      t.arrival_odometer_m, t.ended_at - t.started_at)::text
           from trips.route_norm_trips(:'a', now() - interval '28 days', now()) t where t.id = :'t1'),
          '(town-westlands,done,arrived,f,5200,100000,105300,00:40:00)',
          'each with its route key, how it closed, its GPS distance, its odometer at both ends and its times');
select is((select row(t.route_key, t.close_reason, t.stale_close)::text
           from trips.route_norm_trips(:'a', now() - interval '28 days', now()) t where t.id = :'t3'),
          '(westlands-town,stale,t)', 'a trip closed stale is read too, and says so');
select t.started_at as k_at, t.id as k_id
from trips.route_norm_trips(:'a', now() - interval '28 days', now(), null, null, 2) t
order by t.started_at desc, t.id desc limit 1 \gset
select is((select array_agg(t.id) from trips.route_norm_trips(:'a', now() - interval '28 days', now(), :'k_at', :'k_id', 2) t),
          array[:'t3'::uuid], 'the page after the first two is the third trip');
select tap.throws_hint(format('select * from trips.route_norm_trips(%L, now() - interval ''93 days'', now())', :'a'),
                       'RD400', 'range_invalid', 'a span over 92 days is refused');
select tap.throws_hint(format('select * from trips.route_norm_trips(%L, now(), now())', :'a'),
                       'RD400', 'range_invalid', 'an empty span is refused');
select tap.throws_hint(format('select * from trips.route_norm_trips(%L, now() - interval ''1 day'', now(), now(), null)', :'a'),
                       'RD400', 'range_invalid', 'half a keyset is refused');
select tap.throws_hint(format('select * from trips.route_norm_trips(%L, now() - interval ''1 day'', now(), null, null, 0)', :'a'),
                       'RD400', 'limit_invalid', 'a limit of 0 is refused');
select tap.throws_hint(format('select * from trips.route_norm_trips(%L, now() - interval ''1 day'', now(), null, null, 1001)', :'a'),
                       'RD400', 'limit_invalid', 'a limit over 1000 is refused');

create function pg_temp.norm(p_route text, p_band integer, p_trips integer) returns jsonb language sql as $$
    select jsonb_build_object('route_key', p_route, 'band', p_band, 'trips', p_trips,
                              'duration_p25_s', 1800, 'duration_p50_s', 2100, 'duration_p75_s', 2700,
                              'distance_p25_m', 9000, 'distance_p50_m', 9400, 'distance_p75_m', 10100,
                              'distance_source', 'odometer')
$$;
select jsonb_build_array(pg_temp.norm('town-westlands', 5, 12), pg_temp.norm('town-westlands', 16, 3),
                         pg_temp.norm('town-westlands', 20, 6), pg_temp.norm('westlands-town', 10, 7)) as norms \gset

select is(trips.route_norms_apply(:'a', jsonb_build_array(pg_temp.norm('ngara-town', 5, 9))
                                        || :'norms'::jsonb), 5, 'the worker''s norms are written and counted');
select is(trips.route_norms_apply(:'b', jsonb_build_array(pg_temp.norm('town-westlands', 5, 40))), 1,
          'another tenant''s norms are written');
select is(trips.route_norms_apply(:'a', :'norms'), 4, 'the next pass replaces them');
select is((select string_agg(route_key || '/' || band, ' ' order by route_key, band) from trips.route_norms
           where tenant_id = :'a'),
          'town-westlands/5 town-westlands/16 town-westlands/20 westlands-town/10',
          'whole: a route the pass no longer found is gone');
select is((select trips from trips.route_norms where tenant_id = :'b'), 40, 'and the other tenant''s norms are untouched');
select is((select row(trips, duration_p25_s, duration_p50_s, duration_p75_s, distance_p25_m, distance_p50_m,
                      distance_p75_m, distance_source, computed_at = now())::text
           from trips.route_norms where tenant_id = :'a' and route_key = 'westlands-town' and band = 10),
          '(7,1800,2100,2700,9000,9400,10100,odometer,t)', 'each row keeps what the worker sent and when');

create function pg_temp.refused(p_tenant uuid, p_rows jsonb, p_desc text) returns text language sql as $$
    select tap.throws_hint(format('select trips.route_norms_apply(%L, %L)', p_tenant, p_rows),
                           'RD400', 'norms_invalid', p_desc)
$$;
select pg_temp.refused(null, :'norms', 'a tenant is required');
select pg_temp.refused(:'a', '{}', 'the rows are an array');
select pg_temp.refused(:'a', null, 'the rows are required');
select pg_temp.refused(:'a', (select jsonb_agg(pg_temp.norm('r-' || i, 5, 5)) from generate_series(1, 5001) i),
                       'at most 5000 rows');
select pg_temp.refused(:'a', '[1]', 'each row is an object');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) - 'trips'), 'a row has every key');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"vehicle_id": "x"}'),
                       'a row has no other key');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"route_key": 7}'),
                       'a route key is a string');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"band": "5"}'),
                       'a band is a JSON number');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"distance_source": 1}'),
                       'a distance source is a string');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('Town-Westlands', 5, 12)), 'a route key is lowercase');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 24, 12)), 'a band is 0..23');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"band": 5.5}'),
                       'a band is a whole hour');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 0)), 'a norm has a trip');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"duration_p25_s": 2200}'),
                       'the duration percentiles ascend');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"distance_p75_m": 2000001}'),
                       'a distance is at most 2000 km');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"duration_p75_s": 99999999999}'),
                       'a duration past the integer range is refused, not an error');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12) || '{"distance_source": "guess"}'),
                       'the source is odometer or gps');
select pg_temp.refused(:'a', jsonb_build_array(pg_temp.norm('town-westlands', 5, 12), pg_temp.norm('town-westlands', 5, 8)),
                       'one row per route and band');
select pg_temp.refused(gen_random_uuid(), :'norms', 'the tenant exists');
select is((select count(*) from trips.route_norms where tenant_id = :'a'), 4::bigint,
          'a refused pass leaves the norms as they were');

set local role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is((select count(*) from trips.route_norms), 1::bigint, 'a tenant sees only its own norms');
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from trips.route_norms), 4::bigint, 'and the owning tenant sees its own');
reset role;
select set_config('app.tenant_id', '', true);

create function pg_temp.bands(p_actor uuid, p_route text default null) returns text language sql as $$
    select string_agg(route_key || '/' || band_start_hour || '-' || band_end_hour || '/' || trips, ' '
                      order by route_key, band_start_hour)
    from trips.route_norms_for(p_actor, current_setting('tap.a')::uuid, p_route)
$$;
select set_config('tap.a', :'a', false);
select is(pg_temp.bands(:'owner_a'), 'town-westlands/5-10/12 town-westlands/20-5/6 westlands-town/10-16/7',
          'an owner reads each band with enough trips, ending at the next start hour and wrapping past midnight');
select is((select row(duration_p25_s, duration_p50_s, duration_p75_s, distance_p25_m, distance_p50_m, distance_p75_m,
                      distance_source, computed_at = now())::text
           from trips.route_norms_for(:'owner_a', :'a', 'westlands-town')),
          '(1800,2100,2700,9000,9400,10100,odometer,t)', 'with its percentiles, their source and when they were worked out');
select is(pg_temp.bands(:'owner_a', 'westlands-town'), 'westlands-town/10-16/7', 'one route reads alone');
select is(pg_temp.bands(:'owner_a', 'ngara-town'), null, 'a route with no norms reads nothing');
select is(pg_temp.bands(:'viewer_a'), null,
          'a member scoped to one vehicle reads no usual trip, since a band may be another vehicle''s times alone');
select is(pg_temp.bands(:'viewer_a', 'westlands-town'), null, 'not for one route either');
select is(pg_temp.bands(:'viewer_all'), pg_temp.bands(:'owner_a'), 'a member who sees every vehicle reads them all');
select tap.throws_hint(format('select * from trips.route_norms_for(%L, %L)', :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'another tenant''s owner cannot read them');
select tap.throws_hint(format('select * from trips.route_norms_for(%L, %L)', :'ops', :'a'),
                       'RD403', 'not_a_member', 'staff without a support grant cannot read them');
select tap.throws_hint(format('select * from trips.route_norms_for(%L, %L, %L)', :'owner_a', :'a', 'Town-Westlands'),
                       'RD400', 'route_key_invalid', 'a route key is lowercase');
select tap.throws_hint(format('select * from trips.route_norms_for(%L, %L, %L)', :'owner_a', :'a', ''),
                       'RD400', 'route_key_invalid', 'an empty route key is refused');
select tap.throws_hint(format('select * from trips.route_norms_for(%L, %L, %L)', :'owner_a', :'a', repeat('a', 61)),
                       'RD400', 'route_key_invalid', 'a route key is at most 60 characters');

select changed as ch from trips.thresholds_set(:'sup', (trips.thresholds_active()).version, '{"norm_min_trips": 3}') \gset
select is(pg_temp.bands(:'owner_a'),
          'town-westlands/5-10/12 town-westlands/16-20/3 town-westlands/20-5/6 westlands-town/10-16/7',
          'a lower minimum shows the stored thin band');
select changed as ch from trips.thresholds_set(:'sup', (trips.thresholds_active()).version, '{"norm_min_trips": 7}') \gset
select is(pg_temp.bands(:'owner_a'), 'town-westlands/5-10/12 westlands-town/10-16/7',
          'a higher minimum hides bands at once, with no new pass');
select changed as ch from trips.thresholds_set(:'sup', (trips.thresholds_active()).version,
                                               '{"norm_min_trips": 1, "norm_band_hours": [6, 12]}') \gset
select is(pg_temp.bands(:'owner_a'),
          'town-westlands/5-6/12 town-westlands/16-6/3 town-westlands/20-6/6 westlands-town/10-12/7',
          'a stored band that is no longer a start hour ends at the next active start');
select changed as ch from trips.thresholds_set(:'sup', (trips.thresholds_active()).version, '{"norm_band_hours": [5]}') \gset
select is((select band_end_hour from trips.route_norms_for(:'owner_a', :'a', 'town-westlands') where band_start_hour = 5),
          5::smallint, 'with one band, a band ends where it starts');

select is(trips.route_norms_apply(:'a', '[]'), 0, 'an empty pass clears the tenant''s norms');
select is(pg_temp.bands(:'owner_a'), null, 'and the owner reads no usual trip');

select * from finish();
