-- The owner app's fleet list: fleet.vehicle_statuses returns latest_positions' rows with since (when the vehicle
-- entered its moving or stopped state, or went silent) and place_name (the zone, else a named learned place that is
-- not dismissed, else null). Nothing is named or dated for a quarantined fix or a vehicle that never reported.
select plan(11);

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
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 003C', null)).id as v3 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 004C', null)).id as v4 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 005C', null)).id as v5 \gset
select tap.luhn_imei('35400239613201') as d1 \gset
select tap.luhn_imei('35400239613202') as d2 \gset
select tap.luhn_imei('35400239613203') as d3 \gset
select tap.luhn_imei('35400239613205') as d5 \gset
select tap.mk_device(d, :'a') from unnest(array[:'d1', :'d2', :'d3', :'d5']) d;
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
select :'a', x.v, x.d, now() - interval '2 days', null
from (values (:'v1'::uuid, :'d1'), (:'v2'::uuid, :'d2'), (:'v3'::uuid, :'d3'), (:'v5'::uuid, :'d5')) x(v, d);

select date_trunc('second', now()) as t0 \gset
create function pg_temp.feed(p_imei text, p_fixes jsonb) returns void language sql as $$
    select from telemetry.ingest_batch(p_imei, 'tap:1', decode('0801', 'hex'),
        (select jsonb_agg(tap.rec(current_setting('tap.t0')::timestamptz - (f ->> 0)::interval, (f ->> 1)::float8,
                                  (f ->> 2)::float8, f -> 3, (f ->> 4)::integer) order by (f ->> 0)::interval desc)
         from jsonb_array_elements(p_fixes) f))
$$;
select set_config('tap.t0', :'t0', false);
select pg_temp.feed(:'d1', '[["3 hours", -1.2505, 36.9005, {}, 40], ["2 hours", -1.2505, 36.9005, {"240": 0}, 30],
                             ["90 minutes", -1.2505, 36.9005, {"240": 1}, 0], ["60 minutes", -1.2505, 36.9005, {}, 35],
                             ["2 minutes", -1.2505, 36.9005, {}, 20]]');
select pg_temp.feed(:'d2', '[["30 hours", -1.2, 36.9, {}, 50], ["5 hours", -1.2, 36.9, {}, 0],
                             ["1 minute", -1.2, 36.9, {}, 0]]');
select pg_temp.feed(:'d3', '[["3 hours", -1.3, 36.8, {}, 40], ["2 hours", -1.3, 36.8, {}, 0]]');
update devices.devices set quarantined = true where imei = :'d5';
select pg_temp.feed(:'d5', '[["1 minute", -1.2, 36.9, {}, 0]]');

insert into fleet.zone_sets(tenant_id, version, status, published_at) values (:'a', 1, 'published', now())
returning id as zs \gset
insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m)
values (:'a', :'zs', 'Githurai Stage', -1.2, 36.9, 300);
insert into fleet.learned_places(tenant_id, cell_size, cell_lat, cell_lon, kind, name, name_source, lat, lon, visits,
                                 first_seen, last_seen, status)
values (:'a', 1000, -1251, 36900, 'stop', 'Kahawa Stage', 'owner', -1.2505, 36.9005, 3, now(), now(), 'candidate'),
       (:'a', 1000, -1251, 36900, 'turn', 'Old Kahawa', 'owner', -1.2505, 36.9005, 99, now(), now(), 'dismissed'),
       (:'a', 1000, -1200, 36900, 'stop', 'Githurai Learned', 'owner', -1.2, 36.9, 9, now(), now(), 'candidate');

create function pg_temp.st(p_actor uuid, p_plate text) returns text language sql as $$
    select concat_ws(' | ', s.moving::text, s.stale::text, s.since - current_setting('tap.t0')::timestamptz, s.place_name)
    from fleet.vehicle_statuses(p_actor, current_setting('tap.tenant')::uuid) s where s.plate = p_plate
$$;
select set_config('tap.tenant', :'a', false);

select is((select array_agg(s.plate order by n) from fleet.vehicle_statuses(:'owner_a', :'a') with ordinality s(
               vehicle_id, plate, imei, t, r, lat, lon, angle, speed, ign, online, stale, q, moving, zone, since, place, n)),
          array['KDC 001C', 'KDC 002C', 'KDC 003C', 'KDC 004C', 'KDC 005C'], 'every active vehicle, in plate order');
select is(pg_temp.st(:'owner_a', 'KDC 001C'), 'true | false | -01:30:00 | Kahawa Stage',
          'a moving vehicle is moving since the first fix after its last stop, at the learned place it stands in');
select is(pg_temp.st(:'owner_a', 'KDC 002C'), 'false | false | -05:00:00 | Githurai Stage',
          'a vehicle stopped all day is stopped since its oldest fix in 24 hours, named by the zone first');
select is(pg_temp.st(:'owner_a', 'KDC 003C'), 'false | true | -02:00:00',
          'a silent vehicle is offline since its last fix, in no named place');
select is((select row(s.imei, s.since, s.place_name)::text from fleet.vehicle_statuses(:'owner_a', :'a') s
           where s.plate = 'KDC 004C'), row(null::text, null::timestamptz, null::text)::text,
          'a vehicle with no tracker has no time and no place');
select is((select row(s.quarantined, s.since, s.place_name)::text from fleet.vehicle_statuses(:'owner_a', :'a') s
           where s.plate = 'KDC 005C'), row(true, null::timestamptz, null::text)::text,
          'a quarantined fix is neither dated nor named, even inside a zone');
select is((select array_agg(row(l.*)::text order by l.plate) from fleet.latest_positions(:'owner_a', :'a') l),
          (select array_agg(row(s.vehicle_id, s.plate, s.imei, s.time, s.received_at, s.lat, s.lon, s.angle, s.speed,
                                s.ignition, s.online, s.stale, s.quarantined, s.moving, s.zone_name)::text order by s.plate)
           from fleet.vehicle_statuses(:'owner_a', :'a') s),
          'the position columns are latest_positions'' own');
select is((select array_agg(s.plate) from fleet.vehicle_statuses(:'member_a', :'a') s), array['KDC 001C'],
          'a scoped member lists only their plates');
select is(pg_temp.st(:'member_a', 'KDC 001C'), pg_temp.st(:'owner_a', 'KDC 001C'), 'and reads the same status');
select is(pg_temp.st(:'owner_a', 'KDC 001C'), 'true | false | -01:30:00 | Kahawa Stage', 'a repeat read is the same');
select tap.throws_hint(format('select * from fleet.vehicle_statuses(%L, %L)', :'owner_b', :'a'),
                       'RD403', 'not_a_member', 'an actor who is not a member of the tenant is refused');

select * from finish();
