-- trips.engine_work_list: who has work, on which device link and between which bounds, in what order, at what
-- cost, and for whom; and trips.engine_attempt_failed, which sends a failed vehicle to the back of it.
select plan(27);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
update tenancy.tenants set status = 'suspended' where id = :'b';
select tap.luhn_imei('35400239612001') as d1 \gset
select tap.luhn_imei('35400239612002') as d2 \gset
select tap.luhn_imei('35400239612003') as d3 \gset
select tap.luhn_imei('35400239612004') as d4 \gset
select tap.luhn_imei('35400239612005') as d5 \gset
select tap.luhn_imei('35400239612006') as d6 \gset
select tap.luhn_imei('35400239612007') as d7 \gset
select tap.luhn_imei('35400239612008') as d8 \gset
select tap.mk_device(d, :'a') from unnest(array[:'d1', :'d2', :'d3', :'d4', :'d5', :'d6', :'d8']) d;
select tap.mk_device(:'d7', :'b');
select date_trunc('hour', now()) - interval '12 hours' as t0 \gset

insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWL 001A') returning id as v1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWL 002A') returning id as v2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWL 003A') returning id as idle \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWL 004A') returning id as quarantined \gset
insert into fleet.vehicles(tenant_id, plate, status) values (:'a', 'KWL 005A', 'sold') returning id as sold \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWL 006A') returning id as unfitted \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KWL 007A') returning id as suspended \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWL 008A') returning id as v8 \gset

insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'v1', :'d1', :'t0', :'t0'::timestamptz + interval '4 hours'),
    (:'a', :'v1', :'d2', :'t0'::timestamptz + interval '4 hours', null),
    (:'a', :'v8', :'d1', :'t0'::timestamptz + interval '4 hours', null),
    (:'a', :'v2', :'d3', :'t0', null),
    (:'a', :'idle', :'d4', :'t0', null),
    (:'a', :'quarantined', :'d5', :'t0', null),
    (:'a', :'sold', :'d6', :'t0', null),
    (:'a', :'unfitted', :'d8', :'t0'::timestamptz + interval '6 hours', null),
    (:'b', :'suspended', :'d7', :'t0', null);

insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, quarantined)
select x.imei, :'t0'::timestamptz + x.at, :'a', -1.3, 36.8, '{}', md5('{}')::uuid, x.quarantined
from (values (:'d1', interval '1 hour', false), (:'d1', interval '2 hours', false), (:'d1', interval '3 hours', false),
             (:'d1', interval '4 hours', false), (:'d1', interval '5 hours', false),
             (:'d2', interval '2 hours', false), (:'d2', interval '4 hours', false), (:'d2', interval '5 hours', false),
             (:'d3', interval '1 hour', false), (:'d3', interval '2 hours', false),
             (:'d4', interval '1 hour', false),
             (:'d5', interval '1 hour', false), (:'d5', interval '2 hours', true),
             (:'d6', interval '1 hour', false), (:'d7', interval '1 hour', false), (:'d8', interval '1 hour', false))
     as x(imei, at, quarantined);
insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon, quarantined)
select distinct on (p.imei) p.imei, p.tenant_id, p.time, p.time, p.lat, p.lon, p.quarantined
from telemetry.positions p
where p.imei in (:'d1', :'d2', :'d3', :'d4', :'d5', :'d6', :'d7', :'d8')
order by p.imei, p.time desc;

select trips_written from trips.engine_apply(:'v1', '{}', :'t0'::timestamptz + interval '1 hour', 1, 1, '[]');
select trips_written from trips.engine_apply(:'v2', '{}', :'t0'::timestamptz + interval '1 hour', 1, 1, '[]');
select trips_written from trips.engine_apply(:'idle', '{}', :'t0'::timestamptz + interval '1 hour', 1, 1, '[]');
select trips_written from trips.engine_apply(:'quarantined', '{}', :'t0'::timestamptz + interval '30 minutes', 1, 1, '[]');
update trips.engine_states set updated_at = now() - interval '2 hours' where vehicle_id = :'v1';
update trips.engine_states set updated_at = now() - interval '1 hour' where vehicle_id = :'v2';

select tap.throws_hint('select * from trips.engine_work_list(0)', 'RD400', 'limit_invalid', 'a limit of 0 is refused');
select tap.throws_hint('select * from trips.engine_work_list(1001)', 'RD400', 'limit_invalid', 'and one above 1000');
select tap.throws_hint('select * from trips.engine_work_list(null)', 'RD400', 'limit_invalid', 'and a null one');

create temp table scans_before as
    select coalesce(sum(seq_scan), 0) as seq, coalesce(sum(idx_scan), 0) as idx
    from pg_stat_xact_user_tables
    where relid in (select inhrelid from pg_inherits where inhparent = 'telemetry.positions'::regclass);
set enable_seqscan = off;
select is((select count(*) from trips.engine_work_list(10)), 3::bigint, 'three vehicles have work');
reset enable_seqscan;
select is((select coalesce(sum(seq_scan), 0) from pg_stat_xact_user_tables
           where relid in (select inhrelid from pg_inherits where inhparent = 'telemetry.positions'::regclass)),
          (select seq from scans_before), 'finding it never scans the positions table');
select ok((select coalesce(sum(idx_scan), 0) from pg_stat_xact_user_tables
           where relid in (select inhrelid from pg_inherits where inhparent = 'telemetry.positions'::regclass))
          > (select idx from scans_before), 'it probes the (imei, time) index instead');

select is((select array_agg(w.vehicle_id order by w.n)
           from trips.engine_work_list(10) with ordinality w(vehicle_id, tenant_id, imei, after, until, n)),
          array[:'v8', :'v1', :'v2']::uuid[], 'a vehicle the engine has never seen first, then the one served longest ago');
select is((select row(w.tenant_id, w.imei, w.after, w.until)::text from trips.engine_work_list(10) w where w.vehicle_id = :'v1'),
          row(:'a'::uuid, :'d1', :'t0'::timestamptz + interval '1 hour', :'t0'::timestamptz + interval '4 hours')::text,
          'a swapped vehicle reads its old device first, from its cursor to the swap');
select is((select row(w.imei, w.after, w.until)::text from trips.engine_work_list(10) w where w.vehicle_id = :'v8'),
          row(:'d1', :'t0'::timestamptz + interval '4 hours' - interval '1 microsecond', null::timestamptz)::text,
          'a new vehicle starts at its link, so the device''s row exactly at the swap is its own');
select ok(not exists (select 1 from trips.engine_work_list(10) w where w.vehicle_id = :'idle'),
          'a vehicle with nothing past its cursor is not listed');
select ok(not exists (select 1 from trips.engine_work_list(10) w where w.vehicle_id = :'quarantined'),
          'nor one whose device''s latest report is quarantined');
select ok(not exists (select 1 from trips.engine_work_list(10) w where w.vehicle_id = :'sold'),
          'nor a sold vehicle');
select ok(not exists (select 1 from trips.engine_work_list(10) w where w.vehicle_id = :'unfitted'),
          'nor one whose device reported only before it was fitted');
select ok(not exists (select 1 from trips.engine_work_list(10) w where w.vehicle_id = :'suspended'),
          'nor a vehicle of a suspended tenant');
select is((select array_agg(w.vehicle_id) from trips.engine_work_list(1) w), array[:'v8']::uuid[],
          'the limit keeps the head of the queue');

select trips_written from trips.engine_apply(:'v1', '{}', :'t0'::timestamptz + interval '3 hours', 3, 1, '[]');
select is((select row(w.imei, w.after, w.until)::text from trips.engine_work_list(10) w where w.vehicle_id = :'v1'),
          row(:'d2', :'t0'::timestamptz + interval '4 hours' - interval '1 microsecond', null::timestamptz)::text,
          'once the old device is read to the swap, the vehicle moves to its new device from the swap');
select is((select array_agg(w.vehicle_id order by w.n)
           from trips.engine_work_list(10) with ordinality w(vehicle_id, tenant_id, imei, after, until, n)),
          array[:'v8', :'v2', :'v1']::uuid[], 'and the vehicle just served goes to the back');

update trips.engine_states set updated_at = now() - interval '30 minutes' where vehicle_id = :'v1';
select trips.engine_attempt_failed(:'v8');
select is((select array_agg(w.vehicle_id order by w.n)
           from trips.engine_work_list(10) with ordinality w(vehicle_id, tenant_id, imei, after, until, n)),
          array[:'v2', :'v1', :'v8']::uuid[], 'a vehicle whose batch failed goes to the back, so it cannot hold the head');
select is((select row(w.imei, w.after, w.until)::text from trips.engine_work_list(10) w where w.vehicle_id = :'v8'),
          row(:'d1', :'t0'::timestamptz + interval '4 hours' - interval '1 microsecond', null::timestamptz)::text,
          'and keeps its bounds: a new vehicle set aside still starts at its link');
select is((select row(s.state, s.cursor_time, s.cursor_seq, s.engine_version)::text from trips.engine_state_get(:'v8') s),
          row('{}'::jsonb, null::timestamptz, null::bigint, 1)::text,
          'it gets the row engine_apply would create: an empty state and no cursor');
select row(s.state, s.cursor_time, s.cursor_seq, s.engine_version)::text as v1_before
from trips.engine_state_get(:'v1') s \gset
select trips.engine_attempt_failed(:'v1');
select is((select row(s.state, s.cursor_time, s.cursor_seq, s.engine_version)::text from trips.engine_state_get(:'v1') s),
          :'v1_before', 'a served vehicle set aside keeps its state, cursor and engine version');
select is((select s.updated_at from trips.engine_states s where s.vehicle_id = :'v1'), now(),
          'and only its place in the queue moves');
select tap.throws_hint('select trips.engine_attempt_failed(gen_random_uuid())',
                       'RD404', 'vehicle_not_found', 'an unknown vehicle is refused');

set role rada_worker;
select is((select count(*) from trips.engine_work_list(10)), 3::bigint, 'rada_worker can call it');
reset role;
set role rada_api;
select throws_ok('select * from trips.engine_work_list(10)', '42501', null, 'rada_api cannot');
reset role;
set role rada_worker;
select lives_ok(format('select trips.engine_attempt_failed(%L)', :'v2'), 'rada_worker can set a vehicle aside');
reset role;
set role rada_api;
select throws_ok(format('select trips.engine_attempt_failed(%L)', :'v2'), '42501', null, 'rada_api cannot');
reset role;

select * from finish();
