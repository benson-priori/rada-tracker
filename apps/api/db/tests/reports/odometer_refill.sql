-- trips.odometer_refill: counts past operating days again from the stored readings, shows what would change unless
-- told to write, and leaves alone a day the engine is still reading and a day without readings.
select plan(13);

select tap.mk_tenant('Refill A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611800') as d1 \gset
select tap.luhn_imei('35400239611900') as d2 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDR 001A');
select tap.mk_device(:'d2', :'a', 'assigned', 'KDR 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDR 001A', null)).id as v1 \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to)
values (:'a', :'v1', :'d1', '2026-10-01 00:00:00+00', '2026-10-16 12:00:00+00'),
       (:'a', :'v1', :'d2', '2026-10-16 12:00:00+00', null);

create function pg_temp.odo(p_imei text, p_at timestamptz, p_odo bigint) returns void language sql as $$
    insert into telemetry.positions(imei, time, lat, lon, io, io_hash)
    select p_imei, p_at, -1.3 + random() / 1000, 36.8, x.io, md5(x.io::text)::uuid
    from (select jsonb_build_object('16', p_odo, '239', 1) as io) x
$$;
create function pg_temp.apply(p_vehicle uuid, p_imei text, p_at timestamptz) returns void language sql as $$
    select null from trips.engine_apply(p_vehicle, '{}', p_at,
                                        (select max(p.seq) from telemetry.positions p where p.imei = p_imei and p.time = p_at),
                                        1, '[]')
$$;
create function pg_temp.days(p_vehicle uuid) returns text language sql as $$
    select string_agg(to_char(o.operating_day, 'DD') || '=' || o.km_m, ' ' order by o.operating_day)
    from trips.odometer_days o where o.vehicle_id = p_vehicle
$$;
create function pg_temp.refill(p_write boolean) returns text language sql as $$
    select coalesce(string_agg(to_char(r.day, 'DD') || ':' || coalesce(r.was_m::text, 'none') || '>' || r.now_m, ' '
                               order by r.day), 'nothing')
    from trips.odometer_refill('2026-10-10', '2026-10-17', p_write) r
$$;

select pg_temp.odo(:'d1', '2026-10-14 23:59:30+00', 1000);
select pg_temp.odo(:'d1', '2026-10-15 00:00:30+00', 1500);
select pg_temp.odo(:'d1', '2026-10-15 00:01:30+00', 2500);
select pg_temp.odo(:'d1', '2026-10-16 11:58:00+00', 2500);
select pg_temp.odo(:'d1', '2026-10-16 11:59:00+00', 3200);
select pg_temp.odo(:'d2', '2026-10-16 12:01:00+00', 70000);
select pg_temp.odo(:'d2', '2026-10-16 12:02:00+00', 70400);
select pg_temp.odo(:'d2', '2026-10-17 06:00:00+00', 70400);
select pg_temp.odo(:'d2', '2026-10-17 06:01:00+00', 70900);
select pg_temp.apply(:'v1', :'d1', '2026-10-16 11:59:00+00');
select pg_temp.apply(:'v1', :'d2', '2026-10-17 06:01:00+00');
select is(pg_temp.days(:'v1'), '14=0 15=1500 16=1100 17=500', 'the live count, across a tracker swap');
select is(pg_temp.refill(false), 'nothing', 'a refill of days counted live finds the same km');

insert into trips.odometer_days(tenant_id, operating_day, vehicle_id, km_m, anomalies, decreases, first_at,
                                last_at)
values (:'a', '2026-10-12', :'v1', 7000, 0, 0, '2026-10-12 06:00:00+00', '2026-10-12 07:00:00+00');
delete from trips.odometer_days where vehicle_id = :'v1' and operating_day = '2026-10-15';
update trips.odometer_days set km_m = 400, anomalies = 3 where vehicle_id = :'v1' and operating_day = '2026-10-16';
update trips.odometer_days set km_m = 1 where vehicle_id = :'v1' and operating_day = '2026-10-17';

select is(pg_temp.refill(false), '15:none>1500 16:400>1100', 'a day never counted and one counted in part are shown');
select is(pg_temp.days(:'v1'), '12=7000 14=0 16=400 17=1', 'and looking changes nothing');
select is(pg_temp.refill(true), '15:none>1500 16:400>1100', 'writing returns the same days');
select is(pg_temp.days(:'v1'), '12=7000 14=0 15=1500 16=1100 17=1',
          'and fills them, leaving the day the engine is still reading and the day without readings');
select is((select anomalies from trips.odometer_days where vehicle_id = :'v1' and operating_day = '2026-10-16'), 0,
          'with their counts');
select is(pg_temp.refill(true), 'nothing', 'a second refill has nothing to do');

select pg_temp.odo(:'d2', '2026-10-17 06:02:00+00', 71000);
select pg_temp.apply(:'v1', :'d2', '2026-10-17 06:02:00+00');
select is(pg_temp.days(:'v1'), '12=7000 14=0 15=1500 16=1100 17=101', 'and the live count goes on from where it was');

select tap.throws_hint('select * from trips.odometer_refill(''2026-10-17'', ''2026-10-16'')', 'RD400', 'range_invalid',
                       'days out of order are refused');
select tap.throws_hint('select * from trips.odometer_refill(''2026-08-01'', ''2026-11-01'')', 'RD400', 'range_invalid',
                       'and more than 92 of them');
select tap.throws_hint('select * from trips.odometer_refill(null, ''2026-10-16'')', 'RD400', 'range_invalid',
                       'and a missing end');
select ok(not exists (select 1
                      from unnest(array['rada_api', 'rada_worker', 'rada_listener']) r(name)
                      cross join unnest(array['trips.odometer_refill(date,date,boolean)',
                                              'trips.odometer_tally(text,timestamptz,timestamptz,timestamptz,bigint)']) f(sig)
                      where has_function_privilege(r.name, f.sig, 'execute')),
          'no application role may run the refill or its count');

select * from finish();
