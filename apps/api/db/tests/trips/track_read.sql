-- The owner app's trip track: trips.trip_track returns a trip's fixes oldest first across a device swap, from the
-- devices linked to its vehicle while they were linked, inside the trip's window (to now for a live trip), never a
-- quarantined one, thinned evenly past p_limit keeping the first and the last. Access is trips.visible_trip's.
select plan(12);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDC 001C']);
select tap.mk_member(:'b', :'owner_b', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 001C', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 002C', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDC 003C', null)).id as v3 \gset

create function pg_temp.at(p interval) returns timestamptz language sql as $$
    select date_trunc('hour', now()) - interval '10 hours' + p
$$;
select tap.luhn_imei('35400239613101') as d1 \gset
select tap.luhn_imei('35400239613102') as d2 \gset
select tap.luhn_imei('35400239613103') as d3 \gset
select tap.luhn_imei('35400239613104') as d4 \gset
select tap.mk_device(d, :'a') from unnest(array[:'d1', :'d2', :'d3']) d;
select tap.mk_device(:'d4', :'b');
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'v1', :'d1', pg_temp.at('-1 day'), pg_temp.at('2 hours')),
    (:'a', :'v1', :'d2', pg_temp.at('2 hours'), null),
    (:'a', :'v2', :'d3', pg_temp.at('-1 day'), null),
    (:'b', :'v3', :'d4', pg_temp.at('-1 day'), null);

create function pg_temp.trip(p_tenant uuid, p_vehicle uuid, p_from interval, p_to interval) returns uuid
language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
    values (p_tenant, p_vehicle, case when p_to is null then 'live' else 'done' end, pg_temp.at(p_from),
            pg_temp.at(p_to), 'alpha-bravo', case when p_to is null then null else 'arrived' end,
            core.operating_day(pg_temp.at(p_from)))
    returning id
$$;
select pg_temp.trip(:'a', :'v1', '1 hour', '3 hours') as done \gset
select pg_temp.trip(:'a', :'v1', '4 hours', null) as live \gset
select pg_temp.trip(:'a', :'v2', '1 hour', '3 hours') as unscoped \gset
select pg_temp.trip(:'b', :'v3', '1 hour', '3 hours') as other \gset

insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, quarantined)
select x.imei, pg_temp.at(x.at), x.tenant, x.lat, 36.8, '{}', md5('{}')::uuid, x.quarantined
from (values (:'d1', interval '30 minutes', :'a'::uuid, -1.29, false),
             (:'d1', interval '1 hour', :'a'::uuid, -1.30, false),
             (:'d1', interval '1 hour 30 minutes', :'a'::uuid, -1.31, false),
             (:'d1', interval '1 hour 45 minutes', :'a'::uuid, -1.32, true),
             (:'d2', interval '2 hours', :'a'::uuid, -1.33, false),
             (:'d1', interval '2 hours 30 minutes', :'a'::uuid, -1.39, false),
             (:'d2', interval '2 hours 30 minutes', :'a'::uuid, -1.34, false),
             (:'d2', interval '3 hours', :'a'::uuid, -1.35, false),
             (:'d2', interval '3 hours 30 minutes', :'a'::uuid, -1.36, false),
             (:'d2', interval '5 hours', :'a'::uuid, -1.40, false),
             (:'d2', interval '9 hours', :'a'::uuid, -1.41, false),
             (:'d4', interval '2 hours', :'b'::uuid, -1.50, false))
     as x(imei, at, tenant, lat, quarantined);

create function pg_temp.lats(p_actor uuid, p_trip uuid, p_limit integer default 5000) returns float8[]
language sql as $$
    select array_agg(t.lat order by t.ordinality)
    from trips.trip_track(p_actor, current_setting('tap.a')::uuid, p_trip, p_limit) with ordinality t
$$;
select set_config('tap.a', :'a', false);

select is(pg_temp.lats(:'owner_a', :'done'), array[-1.30, -1.31, -1.33, -1.34, -1.35]::float8[],
          'a done trip reads its fixes oldest first across the device swap, inside its window, none quarantined, '
          'and none from a device after it was unlinked');
select is((select array_agg(row(t.imei, t.time)::text order by t.ordinality)
           from trips.trip_track(:'owner_a', :'a', :'done') with ordinality t
           where t.ordinality in (2, 3)),
          array[row(:'d1', pg_temp.at('1 hour 30 minutes'))::text, row(:'d2', pg_temp.at('2 hours'))::text],
          'each fix keeps the device it came from');
select is(pg_temp.lats(:'member_a', :'done'), pg_temp.lats(:'owner_a', :'done'),
          'a member scoped to the trip''s vehicle reads the same track');
select is(pg_temp.lats(:'owner_a', :'live'), array[-1.40, -1.41]::float8[], 'a live trip reads up to now');
select is(pg_temp.lats(:'owner_a', :'done', 3), array[-1.30, -1.34, -1.35]::float8[],
          'past the limit the track is thinned evenly, keeping the first fix and the last');
select is(pg_temp.lats(:'owner_a', :'done', 0), array[-1.30, -1.35]::float8[],
          'a limit below two still draws the trip end to end');
select is(pg_temp.lats(:'owner_a', :'unscoped'), null::float8[], 'a trip with no fixes returns no rows');
select is(pg_temp.lats(:'owner_a', :'done'), array[-1.30, -1.31, -1.33, -1.34, -1.35]::float8[],
          'a repeat read returns the same track');

create function pg_temp.err(p_actor uuid, p_trip uuid) returns text language plpgsql as $$
declare v_code text; v_msg text; v_hint text;
begin
    perform * from trips.trip_track(p_actor, current_setting('tap.a')::uuid, p_trip);
    return 'no error';
exception when others then
    get stacked diagnostics v_code = returned_sqlstate, v_msg = message_text, v_hint = pg_exception_hint;
    return v_code || ' ' || v_msg || ' ' || coalesce(v_hint, '<null>');
end $$;

select is(pg_temp.err(:'owner_a', gen_random_uuid()), 'RD404 no such trip trip_not_found', 'an unknown trip is not found');
select is(pg_temp.err(:'owner_a', :'other'), 'RD404 no such trip trip_not_found',
          'another tenant''s trip gets the same code, message and hint');
select is(pg_temp.err(:'member_a', :'unscoped'), 'RD404 no such trip trip_not_found',
          'and so does a trip on a vehicle outside the member''s scope, never zero rows');
select tap.throws_hint(format('select * from trips.trip_track(%L, %L, %L)', :'owner_b', :'a', :'done'),
                       'RD403', 'not_a_member', 'an actor who is not a member of the tenant is refused first');

select * from finish();
