-- Learned routes (0059): the worker's publish of what its learning found, every check before anything is written,
-- the routes the engine reads, the carry across the owner's and the automatic zone publish, and the learning's reads.
select plan(57);

select tap.mk_tenant('Routes A') as a \gset
select tap.mk_tenant('Routes B') as b \gset
select tap.mk_tenant('Routes C') as c \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select fleet.zone_upsert(:'owner_a', :'a', null, 'Town', -1.2864, 36.8237, 150, true);
select fleet.zone_upsert(:'owner_a', :'a', null, 'Westlands', -1.2676, 36.8108, 200, true);
select fleet.zone_upsert(:'owner_a', :'a', null, 'Ngara', -1.2740, 36.8290, 150, true);
select fleet.zone_upsert(:'owner_a', :'a', null, 'Odeon', -1.2833, 36.8260, 60);
select fleet.zone_set_publish(:'owner_a', :'a');
select fleet.zone_upsert(:'owner_b', :'b', null, 'Kasarani', -1.2210, 36.8970, 200, true);
select fleet.zone_set_publish(:'owner_b', :'b');

create function pg_temp.zone(p_tenant uuid, p_name text) returns uuid language sql stable as $$
    select z.id from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
    where s.tenant_id = p_tenant and s.status = 'published' and lower(z.name) = lower(p_name)
    order by s.version desc limit 1
$$;
create function pg_temp.set_of(p_tenant uuid, p_version integer) returns uuid language sql stable as $$
    select s.id from fleet.zone_sets s where s.tenant_id = p_tenant and s.version = p_version
$$;
select pg_temp.zone(:'a', 'Town') as town1 \gset
select pg_temp.zone(:'a', 'Westlands') as west1 \gset
select pg_temp.zone(:'a', 'Ngara') as ngara1 \gset
select pg_temp.zone(:'a', 'Odeon') as odeon1 \gset
select pg_temp.zone(:'b', 'Kasarani') as kasarani \gset

select tap.luhn_imei('35400239615001') as d1 \gset
select tap.luhn_imei('35400239615002') as d2 \gset
select tap.luhn_imei('35400239615003') as d3 \gset
select tap.mk_device(d, :'a') from unnest(array[:'d1', :'d2']) d;
select tap.mk_device(:'d3', :'b');
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRT 001A') returning id as va1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRT 002A') returning id as va2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KRT 003B') returning id as vb \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'va1', :'d1', now() - interval '40 days', null),
    (:'a', :'va2', :'d2', now() - interval '40 days', null),
    (:'b', :'vb', :'d3', now() - interval '40 days', null);
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time, cursor_seq)
select v.id, v.tenant_id, now(), 1 from fleet.vehicles v where v.id in (:'va1', :'va2', :'vb');

select format('[{"origin": "%1$s", "destination": "%2$s", "confidence": 0.8333, "trips_seen": 40, "days_seen": 12, "vehicles_seen": 2,
                 "checkpoints": [{"lat": -1.28, "lon": 36.82}, {"lat": -1.276, "lon": 36.816}, {"lat": -1.272, "lon": 36.813}]},
                {"origin": "%1$s", "destination": "%2$s", "confidence": 0.2, "trips_seen": 5, "days_seen": 3, "vehicles_seen": 1,
                 "checkpoints": [{"lat": -1.285, "lon": 36.81}, {"lat": -1.27, "lon": 36.809}]},
                {"origin": "%2$s", "destination": "%1$s", "confidence": 0.75, "trips_seen": 30, "days_seen": 10, "vehicles_seen": 2,
                 "checkpoints": [{"lat": -1.272, "lon": 36.813}, {"lat": -1.28, "lon": 36.82}]},
                {"origin": "%1$s", "destination": "%3$s", "confidence": 0.6, "trips_seen": 12, "days_seen": 6, "vehicles_seen": 1,
                 "checkpoints": [{"lat": -1.281, "lon": 36.825}, {"lat": -1.278, "lon": 36.827}, {"lat": -1.276, "lon": 36.828}]}]',
              :'town1', :'west1', :'ngara1') as routes \gset
create function pg_temp.refused(p_routes jsonb, p_desc text) returns text language sql as $$
    select tap.throws_hint(format('select * from fleet.zone_routes_auto_publish(%L, 1, %L)',
                                  current_setting('tap.a'), p_routes),
                           'RD400', 'zone_routes_invalid', p_desc)
$$;
select set_config('tap.a', :'a', false);

select pg_temp.refused(jsonb_set(:'routes', '{0,checkpoints}', '[{"lat": -1.28, "lon": 36.82}]'),
                       'a route of one checkpoint is refused');
select pg_temp.refused(jsonb_set(:'routes', '{0,checkpoints}',
                                 (select jsonb_agg(jsonb_build_object('lat', -1.28, 'lon', 36.82)) from generate_series(1, 9))),
                       'a route of nine checkpoints is refused');
select pg_temp.refused(jsonb_set(:'routes', '{0,confidence}', '1.5'), 'a confidence above 1 is refused');
select pg_temp.refused(jsonb_set(:'routes', '{0,checkpoints,1,lat}', '"-1.276"'), 'a latitude given as a string is refused, not cast');
select pg_temp.refused(jsonb_set(:'routes', '{0,trips_seen}', '1.5'), 'a fraction of a trip is refused');
select pg_temp.refused((:'routes')::jsonb #- '{0,vehicles_seen}', 'a route without its vehicle count is refused');
select pg_temp.refused(jsonb_set(:'routes', '{0,origin}', '"Town"'), 'an origin that is no zone id is refused, not cast');
select pg_temp.refused(jsonb_set(:'routes', '{0,destination}', to_jsonb(:'town1'::text)),
                       'a route back to its own origin is refused');
select pg_temp.refused(jsonb_set(:'routes', '{0,origin}', to_jsonb(:'odeon1'::text)),
                       'a route from a zone that is no terminus is refused');
select pg_temp.refused(jsonb_set(:'routes', '{0,origin}', to_jsonb(:'kasarani'::text)),
                       'a route from another tenant''s terminus is refused');
select pg_temp.refused((select jsonb_agg((:'routes')::jsonb -> 0) from generate_series(1, 101)), 'over 100 routes are refused');
select tap.throws_hint(format('select * from fleet.zone_routes_auto_publish(%L, 2, %L)', :'a', :'routes'),
                       'RD409', 'routes_stale', 'a learning against a version that is not the newest is refused');
select tap.throws_hint(format('select * from fleet.zone_routes_auto_publish(%L, 1, %L)', gen_random_uuid(), :'routes'),
                       'RD404', 'tenant_not_found', 'an unknown tenant is refused');
select is((select count(*) from fleet.zone_sets s where s.tenant_id = :'a'), 1::bigint, 'and a refused call writes nothing');
update tenancy.tenants set status = 'suspended' where id = :'b';
select is((select count(*) from fleet.route_learning_tenants(null, 1000) t where t.tenant_id = :'b'), 0::bigint,
          'the learning does not list a suspended tenant');
select tap.throws_hint(format('select * from fleet.zone_routes_auto_publish(%L, 1, %L)', :'b', '[]'),
                       'RD404', 'tenant_not_found', 'nor publishes for a tenant suspended after it was listed');
select is((select count(*) from fleet.zone_sets s where s.tenant_id = :'b'), 1::bigint, 'which keeps its one version');
update tenancy.tenants set status = 'active' where id = :'b';

select is((select row(version, published, routes, requeued)::text from fleet.zone_routes_auto_publish(:'a', 1, :'routes')),
          '(2,t,4,56)', 'four routes publish version 2 and queue the tenant''s two vehicles for 28 days');
select is((select count(*) from trips.rerun_queue q where q.vehicle_id = :'vb'), 0::bigint,
          'and no other tenant''s vehicle is queued');
select pg_temp.set_of(:'a', 2) as v2 \gset
select is((select row(s.origin, s.created_by is null, s.based_on = pg_temp.set_of(:'a', 1))::text
           from fleet.zone_sets s where s.id = :'v2'), '(routes,t,t)',
          'the new version has origin routes, no creator, and the version it was learned from');
select is((select string_agg(z.name || ':' || z.main, ' ' order by z.name) from fleet.zones z where z.zone_set_id = :'v2'),
          (select string_agg(z.name || ':' || z.main, ' ' order by z.name) from fleet.zones z
           where z.zone_set_id = pg_temp.set_of(:'a', 1)),
          'it holds the same zones');
select isnt(pg_temp.zone(:'a', 'Town'), :'town1'::uuid, 'as new rows of its own');
select is((select count(*) from jsonb_array_elements(fleet.zone_routes_json(:'v2')) r
           where not exists (select 1 from fleet.zones z
                             where z.zone_set_id = :'v2' and z.main and z.id = (r ->> 'origin')::uuid)
              or not exists (select 1 from fleet.zones z
                             where z.zone_set_id = :'v2' and z.main and z.id = (r ->> 'destination')::uuid)),
          0::bigint, 'every route runs between two termini of its own version');
select is((select array_agg((c ->> 'lat')::float8 order by k)
           from jsonb_array_elements(fleet.zone_routes_json(:'v2')) r,
                jsonb_array_elements(r -> 'checkpoints') with ordinality p(c, k)
           where (r ->> 'confidence')::numeric = 0.833),
          array[-1.28, -1.276, -1.272]::float8[], 'the confidence is kept to 3 places and the checkpoints in driving order');
select is((select array_agg(r ->> 'id' order by o)
           from jsonb_array_elements(fleet.zone_routes_json(:'v2')) with ordinality q(r, o)),
          (select array_agg(r.id::text order by r.origin_zone, r.destination_zone, r.id)
           from fleet.zone_routes r where r.zone_set_id = :'v2'),
          'the routes are read by origin, destination and id');
select is((select routes from fleet.zone_set_for_engine(:'a')),
          fleet.zone_routes_json(:'v2'), 'the engine''s newest set is the one with the routes');
select is((select routes from trips.rerun_window(:'va1', core.operating_day(now()) - 3)), fleet.zone_routes_json(:'v2'),
          'the re-run reads the routes of the version it runs under');
select is((select meta ->> 'requeued' from audit.log where what = 'fleet.zone_routes_published' and tenant = :'a'), '56',
          'the publish is audited with the vehicle-days it queued');
select is((select payload ->> 'origin' from core.events where type = 'fleet.zone_set_published'
           and payload ->> 'version' = '2' and payload ->> 'tenant_id' = :'a'), 'routes',
          'and announced as a zone set published by the routes');

select replace(replace(replace(:'routes', :'town1', pg_temp.zone(:'a', 'Town')::text), :'west1',
                             pg_temp.zone(:'a', 'Westlands')::text), :'ngara1', pg_temp.zone(:'a', 'Ngara')::text) as routes2 \gset
select is((select row(version, published, routes, requeued)::text
           from fleet.zone_routes_auto_publish(:'a', 2, jsonb_set(:'routes2', '{0,trips_seen}', '41'))),
          '(2,f,4,0)', 'the same routes with new counts publish nothing and queue nothing');
select is((select count(*) from fleet.zone_sets s where s.tenant_id = :'a'), 2::bigint, 'so no version is added');
select is((select r.trips_seen from fleet.zone_routes r where r.zone_set_id = :'v2' and r.confidence = 0.833), 40,
          'and the set keeps the counts of the learning that published it');
select tap.throws_hint(format('select * from fleet.zone_routes_auto_publish(%L, 1, %L)', :'a', :'routes'),
                       'RD409', 'routes_stale', 'a learning from version 1 is stale once version 2 is out');

select fleet.zone_set_create(:'owner_a', :'a');
select z.id as west_d from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'a' and s.status = 'draft' and z.name = 'Westlands' \gset
select z.id as town_d from fleet.zones z join fleet.zone_sets s on s.id = z.zone_set_id
where s.tenant_id = :'a' and s.status = 'draft' and z.name = 'Town' \gset
select fleet.zone_upsert(:'owner_a', :'a', :'west_d', 'Westlands', -1.2676, 36.8108, 200, false);
select fleet.zone_upsert(:'owner_a', :'a', :'town_d', 'TOWN', -1.2864, 36.8237, 150, true);
select is((fleet.zone_set_publish(:'owner_a', :'a')).version, 3, 'the owner publishes version 3');
select pg_temp.set_of(:'a', 3) as v3 \gset
select is((select string_agg(o.name || '>' || d.name, ' ')
           from fleet.zone_routes r join fleet.zones o on o.id = r.origin_zone join fleet.zones d on d.id = r.destination_zone
           where r.zone_set_id = :'v3'),
          'TOWN>Ngara', 'only the route whose ends are still termini is carried, its end found by name in any case');
select is((select row(n.confidence, n.trips_seen, n.days_seen, n.vehicles_seen, n.learned_at = o.learned_at,
                      (select array_agg(row(c.lat, c.lon)::text order by c.idx) from fleet.zone_route_checkpoints c
                       where c.route_id = n.id)
                      = (select array_agg(row(c.lat, c.lon)::text order by c.idx) from fleet.zone_route_checkpoints c
                         where c.route_id = o.id))::text
           from fleet.zone_routes n, fleet.zone_routes o
           where n.zone_set_id = :'v3' and o.zone_set_id = :'v2' and o.confidence = 0.6),
          '(0.600,12,6,1,t,t)', 'with its confidence, counts, learning time and checkpoints');
select is((select row(meta ->> 'routes', meta ->> 'routes_dropped')::text from audit.log
           where what = 'fleet.zone_set_published' and tenant = :'a' and meta ->> 'version' = '3'),
          '(1,3)', 'the owner''s publish is audited with the routes carried and dropped');

\set depot '{"key": "cell:250:-4600:147800", "name": "Depot", "lat": -1.1500, "lon": 36.9500, "radius_m": 200, "main": false}'
select is((select row(version, published)::text from fleet.zone_set_auto_publish(:'a', format('[%s]', :'depot')::jsonb, '{}', '[]')),
          '(4,t)', 'a learned zone publishes version 4');
select is(jsonb_array_length(fleet.zone_routes_json(pg_temp.set_of(:'a', 4))), 1, 'and carries the route onto it');
select is((select row(version, published)::text from fleet.zone_set_auto_publish(:'a', format('[%s]', :'depot')::jsonb, '{}', '[]')),
          '(4,f)', 'a quiet day publishes nothing');
select is((select count(*) from fleet.zone_routes r where r.tenant_id = :'a'), 6::bigint,
          'and the copies of a set that is not kept go with it');
select throws_ok(format($$insert into fleet.zone_routes(tenant_id, zone_set_id, origin_zone, destination_zone, confidence,
                                                         trips_seen, days_seen, vehicles_seen, learned_at)
                         values (%L, %L, %L, %L, 0.5, 1, 1, 1, now())$$, :'a', pg_temp.set_of(:'a', 4), :'town1', :'ngara1'),
                 '23503', null, 'a route''s ends must be zones of its own set');
select throws_ok(format($$insert into fleet.zone_routes(tenant_id, zone_set_id, origin_zone, destination_zone, confidence,
                                                         trips_seen, days_seen, vehicles_seen, learned_at)
                         values (%L, %L, %L, %L, 0.5, 1, 1, 1, now())$$,
                        :'b', pg_temp.set_of(:'a', 4), pg_temp.zone(:'a', 'Town'), pg_temp.zone(:'a', 'Ngara')),
                 '23503', 'insert or update on table "zone_routes" violates foreign key constraint "zone_routes_zone_set_id_tenant_id_fkey"',
                 'a route''s tenant is its set''s');
select throws_ok(format($$insert into fleet.zone_route_checkpoints(route_id, idx, tenant_id, lat, lon)
                         values (%L, 8, %L, -1.28, 36.82)$$,
                        (select r.id from fleet.zone_routes r where r.zone_set_id = pg_temp.set_of(:'a', 4)), :'b'),
                 '23503', 'insert or update on table "zone_route_checkpoints" violates foreign key constraint "zone_route_checkpoints_route_id_tenant_id_fkey"',
                 'a checkpoint''s tenant is its route''s');
select throws_ok(format($$insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m)
                         values (%L, %L, 'Stray', -1.28, 36.82, 100)$$,
                        :'b', pg_temp.set_of(:'a', 4)),
                 '23503', 'insert or update on table "zones" violates foreign key constraint "zones_zone_set_id_tenant_id_fkey"',
                 'and a zone''s tenant is its set''s');

select is((select row(version, published, routes, requeued)::text from fleet.zone_routes_auto_publish(:'a', 4, '[]')),
          '(5,t,0,56)', 'no routes clears them as a new version');
select is(fleet.zone_routes_json(pg_temp.set_of(:'a', 5)), '[]'::jsonb, 'whose routes read as an empty list');

select is((select string_agg(t.zone_set_version::text, ' ' order by t.zone_set_version)
           from fleet.route_learning_tenants(null, 1000) t where t.tenant_id in (:'a', :'b', :'c')),
          '1 5', 'the learning runs for the tenants with a published set, each at its newest version');
select is((select count(*) from fleet.route_learning_tenants(null, 1000) t, fleet.route_learning_tenants(t.tenant_id, 1000) u
           where u.tenant_id <= t.tenant_id), 0::bigint, 'and pages by tenant id');
select tap.throws_hint('select * from fleet.route_learning_tenants(null, 0)', 'RD400', 'limit_invalid', 'a limit of 0 is refused');

create function pg_temp.trip(p_vehicle uuid, p_version integer, p_status text, p_close text, p_reasons text[],
                             p_from timestamptz) returns uuid language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, reasons, engine_version,
                            start_zone, end_zone, zone_set_version, operating_day)
    select v.tenant_id, v.id, p_status, p_from, p_from + interval '40 minutes', p_close, p_reasons, p_version,
           'Town', 'Westlands', 2, core.operating_day(p_from)
    from fleet.vehicles v where v.id = p_vehicle
    returning id
$$;
select pg_temp.trip(:'va1', 2, 'done', 'arrived', '{}', now() - interval '3 days') as t1 \gset
select pg_temp.trip(:'va2', 2, 'short', 'arrived', '{low_checkpoints}', now() - interval '3 days') as t2 \gset
select pg_temp.trip(:'va1', 2, 'done', 'arrived', '{}', now() - interval '2 days') as t3 \gset
select pg_temp.trip(:'va2', 2, 'short', 'off_route_end', '{off_route_end}', now() - interval '36 hours') as t4 \gset
select pg_temp.trip(:'va1', 2, 'short', 'returned_to_origin', '{returned_to_origin}', now() - interval '30 hours');
select pg_temp.trip(:'va1', 2, 'short', 'timeout', '{timeout}', now() - interval '1 day');
select pg_temp.trip(:'va2', 1, 'done', 'arrived', '{}', now() - interval '1 day');
select pg_temp.trip(:'vb', 2, 'done', 'arrived', '{}', now() - interval '1 day');
select pg_temp.trip(:'va2', 2, 'done', 'arrived', '{}', now() - interval '40 days');

select is((select array_agg(t.id order by t.started_at, t.id)
           from trips.route_learning_trips(:'a', now() - interval '28 days', now(), null, null, 1000) t),
          (select array_agg(x order by s, x) from (values (:'t1'::uuid, now() - interval '3 days'), (:'t2'::uuid, now() - interval '3 days'),
                                                  (:'t3'::uuid, now() - interval '2 days'),
                                                  (:'t4'::uuid, now() - interval '36 hours')) v(x, s)),
          'the learning reads the tenant''s version 2 trips of the span that reached another terminus, on a learned '
          'route or off one, Partial ones too, by start and id');
select is((select row(t.vehicle_id = :'va1', t.start_zone, t.end_zone, t.zone_set_version, t.ended_at - t.started_at)::text
           from trips.route_learning_trips(:'a', now() - interval '28 days', now(), null, null, 1000) t where t.id = :'t3'),
          '(t,Town,Westlands,2,00:40:00)', 'each with its vehicle, zone names, version and times');
select t.started_at as k_at, t.id as k_id
from trips.route_learning_trips(:'a', now() - interval '28 days', now(), null, null, 2) t
order by t.started_at desc, t.id desc limit 1 \gset
select is((select array_agg(t.id) from trips.route_learning_trips(:'a', now() - interval '28 days', now(), :'k_at', :'k_id', 2) t),
          array[:'t3'::uuid, :'t4'::uuid], 'the page after the first two holds the next two');
select tap.throws_hint(format('select * from trips.route_learning_trips(%L, now() - interval ''93 days'', now())', :'a'),
                       'RD400', 'range_invalid', 'a span over 92 days is refused');
select tap.throws_hint(format('select * from trips.route_learning_trips(%L, now(), now())', :'a'),
                       'RD400', 'range_invalid', 'an empty span is refused');
select tap.throws_hint(format('select * from trips.route_learning_trips(%L, now() - interval ''1 day'', now(), now(), null)', :'a'),
                       'RD400', 'range_invalid', 'half a keyset is refused');
select tap.throws_hint(format('select * from trips.route_learning_trips(%L, now() - interval ''1 day'', now(), null, null, 1001)', :'a'),
                       'RD400', 'limit_invalid', 'a limit over 1000 is refused');

select * from finish();
