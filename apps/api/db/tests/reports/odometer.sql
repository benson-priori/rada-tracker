-- Odometer km in trips.engine_apply (reports spec section 3): the sum of IO 16 increases between the stored cursor
-- and the new one, per operating day, with decreases, implausible jumps and breaks in the chain adding nothing.
select plan(27);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611700') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = '2026-10-01 00:00:00+00' where vehicle_id = :'v1';
select '2026-10-15 05:00:00+00'::timestamptz as t0 \gset

create function pg_temp.odo(p_imei text, p_at timestamptz, p_odo bigint, p_quarantined boolean default false)
returns void language sql as $$
    insert into telemetry.positions(imei, time, lat, lon, io, io_hash, quarantined)
    select p_imei, p_at, -1.3 + random() / 1000, 36.8, x.io, md5(x.io::text)::uuid, p_quarantined
    from (select case when p_odo is null then '{"239": 1}'::jsonb else jsonb_build_object('16', p_odo, '239', 1) end as io) x
$$;
create function pg_temp.apply(p_vehicle uuid, p_imei text, p_at timestamptz) returns void language sql as $$
    select null from trips.engine_apply(p_vehicle, '{}', p_at,
                                        (select max(p.seq) from telemetry.positions p where p.imei = p_imei and p.time = p_at),
                                        1, '[]')
$$;
create function pg_temp.km(p_vehicle uuid, p_at timestamptz) returns bigint language sql as $$
    select o.km_m from trips.odometer_days o where o.vehicle_id = p_vehicle and o.operating_day = core.operating_day(p_at)
$$;

select pg_temp.odo(:'d1', :'t0'::timestamptz, 0);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '1 minute', 240);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '2 minutes', 0);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '2 minutes');
select is(pg_temp.km(:'v1', :'t0'), 240::bigint, 'the first reading starts the chain and an increase counts');
select is((select odo_m from trips.engine_states where vehicle_id = :'v1'), 0::bigint,
          'the running reading moves to the new value, a decrease included');

select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '3 minutes', 300);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '210 seconds', 99999, true);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '4 minutes', 210);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '5 minutes', 300);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '5 minutes');
select is(pg_temp.km(:'v1', :'t0'), 630::bigint,
          '5202''s 15 Oct shape, a drop to 0 and a revert, gives 0.63 km where last minus first gives 0.30');
select is((select decreases from trips.odometer_days where vehicle_id = :'v1'), 2, 'both decreases are counted');
select is((select anomalies from trips.odometer_days where vehicle_id = :'v1'), 0, 'and a quarantined row is never read');

select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '5 minutes');
select is(pg_temp.km(:'v1', :'t0'), 630::bigint, 'a repeat at the stored cursor changes nothing');

select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '6 minutes', 400);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '7 minutes', 500);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '6 minutes');
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '7 minutes');
select is(pg_temp.km(:'v1', :'t0'), 830::bigint,
          'an apply to c2 after one to c1, both read from c0, adds only (c1, c2]');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, %L, 1, 1, %L)', :'v1', '{}',
                              :'t0'::timestamptz + interval '6 minutes', '[]'),
                       'RD409', 'cursor_backwards', 'and the stale batch behind it is refused with nothing added');

select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '8 minutes', 5500);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '9 minutes', 5600);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '9 minutes');
select is(pg_temp.km(:'v1', :'t0'), 930::bigint, 'a jump above 150 km/h adds 0, and the chain moves on from it');
select is((select anomalies from trips.odometer_days where vehicle_id = :'v1'), 1, 'and counts one anomaly');

select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '10 minutes', 5700);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '10 minutes', 5750);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '10 minutes');
select is(pg_temp.km(:'v1', :'t0'), 1080::bigint, 'readings sent at the same moment keep the driving between them');
select is((select anomalies from trips.odometer_days where vehicle_id = :'v1'), 1, 'and are no anomaly');
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '601 seconds', 5959);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '601 seconds');
select is(pg_temp.km(:'v1', :'t0'), 1080::bigint, 'but an increase no bus drives in 5 seconds adds 0');
select is((select anomalies from trips.odometer_days where vehicle_id = :'v1'), 2, 'and is an anomaly');

select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '11 minutes', null);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '11 minutes');
select is((select num_nulls(odo_link, odo_at, odo_m) from trips.engine_states where vehicle_id = :'v1'), 3,
          'a reading without IO 16 clears the running reading');
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '12 minutes', 9000);
select pg_temp.odo(:'d1', :'t0'::timestamptz + interval '13 minutes', 9100);
select pg_temp.apply(:'v1', :'d1', :'t0'::timestamptz + interval '13 minutes');
select is(pg_temp.km(:'v1', :'t0'), 1180::bigint, 'and the next reading restarts the chain, adding 0');
select is((select odo_m from trips.engine_states where vehicle_id = :'v1'), 9100::bigint, 'from its own value');

select pg_temp.odo(:'d1', '2026-10-15 23:59:30+00', 9200);
select pg_temp.odo(:'d1', '2026-10-16 00:00:30+00', 9700);
select pg_temp.apply(:'v1', :'d1', '2026-10-16 00:00:30+00');
select is(pg_temp.km(:'v1', '2026-10-16 00:00:30+00'), 500::bigint,
          'an increase across 03:00 Nairobi is credited to the later reading''s operating day');
select is(pg_temp.km(:'v1', '2026-10-15 23:59:30+00'), 1280::bigint, 'and the earlier one keeps its own');
select is((select first_at from trips.odometer_days where vehicle_id = :'v1' and operating_day = core.operating_day('2026-10-16 00:00:30+00')),
          '2026-10-16 00:00:30+00'::timestamptz, 'each day keeps the span of its readings');

update fleet.vehicle_devices set effective_to = '2026-10-17 00:00:00+00' where vehicle_id = :'v1';
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
values (:'a', :'v2', :'d1', '2026-10-17 00:00:00+00', '2026-10-20 00:00:00+00'),
       (:'a', :'v1', :'d1', '2026-10-20 00:00:00+00', null);
select pg_temp.odo(:'d1', '2026-10-18 06:00:00+00', 60000);
select pg_temp.odo(:'d1', '2026-10-20 06:00:00+00', 60000);
select pg_temp.odo(:'d1', '2026-10-20 06:01:00+00', 60100);
select pg_temp.apply(:'v1', :'d1', '2026-10-20 06:01:00+00');
select is(pg_temp.km(:'v1', '2026-10-20 06:01:00+00'), 100::bigint,
          'a device moved to another vehicle and back restarts the chain on the new link, so the km it drove there stay there');
select is(pg_temp.km(:'v1', '2026-10-18 06:00:00+00'), null, 'and the readings it sent from the other vehicle are not this one''s');
select is((select odo_link from trips.engine_states where vehicle_id = :'v1'),
          (select id from fleet.vehicle_devices where vehicle_id = :'v1' and effective_to is null),
          'the running reading names the link it was read under');

select ok(not has_function_privilege('rada_worker', 'trips.odometer_advance(uuid,uuid,timestamptz,timestamptz)', 'execute')
          and not has_function_privilege('rada_api', 'trips.odometer_advance(uuid,uuid,timestamptz,timestamptz)', 'execute'),
          'the helper is reached only through engine_apply');

set local role rada_owner;
select set_config('app.bypass_rls', 'off', true);
select set_config('app.tenant_id', :'b', true);
select is((select count(*) from trips.odometer_days), 0::bigint, 'another tenant sees no odometer days');
select set_config('app.tenant_id', :'a', true);
select is((select count(*) from trips.odometer_days), 3::bigint, 'and the owning tenant sees its own');
reset role;

update fleet.vehicles set tenant_id = :'b' where id = :'v1';
update fleet.vehicle_devices set tenant_id = :'b' where vehicle_id = :'v1' and effective_to is null;
select pg_temp.odo(:'d1', '2026-10-20 06:02:00+00', 60300);
select pg_temp.apply(:'v1', :'d1', '2026-10-20 06:02:00+00');
select is((select array_agg(o.tenant_id::text || ':' || o.km_m order by o.tenant_id = :'b')
           from trips.odometer_days o
           where o.vehicle_id = :'v1' and o.operating_day = core.operating_day('2026-10-20 06:02:00+00')),
          array[:'a' || ':100', :'b' || ':200'],
          'a vehicle moved to another tenant mid-day starts that tenant''s own row, and the first keeps its km');

select * from finish();
