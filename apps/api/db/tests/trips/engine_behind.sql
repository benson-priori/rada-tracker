-- trips.job_engine_behind: which vehicles count as behind, one alert per stall, the clear on catch-up, the page
-- limit, its cost, its refusals, and for whom.
select plan(25);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
update tenancy.tenants set status = 'suspended' where id = :'b';
select tap.luhn_imei('35400239613001') as d1 \gset
select tap.luhn_imei('35400239613002') as d2 \gset
select tap.luhn_imei('35400239613003') as d3 \gset
select tap.luhn_imei('35400239613004') as d4 \gset
select tap.luhn_imei('35400239613005') as d5 \gset
select tap.luhn_imei('35400239613006') as d6 \gset
select tap.luhn_imei('35400239613007') as d7 \gset
select tap.luhn_imei('35400239613008') as d8 \gset
select tap.mk_device(d, :'a') from unnest(array[:'d1', :'d2', :'d3', :'d4', :'d5', :'d6', :'d7']) d;
select tap.mk_device(:'d8', :'b');
select date_trunc('minute', now()) - interval '6 hours' as t0 \gset

insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWB 001A') returning id as s1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWB 002A') returning id as s2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWB 003A') returning id as fresh \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWB 004A') returning id as quarantined \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWB 005A') returning id as caught \gset
insert into fleet.vehicles(tenant_id, plate, status) values (:'a', 'KWB 006A', 'sold') returning id as sold \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KWB 007A') returning id as unserved \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KWB 008A') returning id as suspended \gset

insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'s1', :'d1', :'t0', null),
    (:'a', :'s2', :'d2', :'t0', null),
    (:'a', :'fresh', :'d3', :'t0', null),
    (:'a', :'quarantined', :'d4', :'t0', null),
    (:'a', :'caught', :'d5', :'t0', null),
    (:'a', :'sold', :'d6', :'t0', null),
    (:'a', :'unserved', :'d7', :'t0', null),
    (:'b', :'suspended', :'d8', :'t0', null);

-- Each position is received when it was taken, except d3's second, an old buffer uploaded now.
insert into telemetry.positions(imei, time, received_at, tenant_id, lat, lon, io, io_hash, quarantined)
select x.imei, :'t0'::timestamptz + x.at, coalesce(x.received, :'t0'::timestamptz + x.at), x.tenant, -1.3, 36.8,
       '{}', md5('{}')::uuid, x.quarantined
from (values (:'d1', interval '1 hour', null::timestamptz, :'a'::uuid, false),
             (:'d1', interval '2 hours', null, :'a', false), (:'d1', interval '3 hours', null, :'a', false),
             (:'d2', interval '1 hour', null, :'a', false), (:'d2', interval '3 hours', null, :'a', false),
             (:'d3', interval '1 hour', null, :'a', false), (:'d3', interval '2 hours', now(), :'a', false),
             (:'d4', interval '1 hour', null, :'a', false), (:'d4', interval '2 hours', null, :'a', true),
             (:'d5', interval '1 hour', null, :'a', false), (:'d5', interval '2 hours', null, :'a', false),
             (:'d6', interval '1 hour', null, :'a', false), (:'d6', interval '2 hours', null, :'a', false),
             (:'d7', interval '1 hour', null, :'a', false), (:'d7', interval '2 hours', null, :'a', false),
             (:'d8', interval '1 hour', null, :'b', false), (:'d8', interval '2 hours', null, :'b', false))
     as x(imei, at, received, tenant, quarantined);
insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon, quarantined)
select distinct on (p.imei) p.imei, p.tenant_id, p.time, p.received_at, p.lat, p.lon, p.quarantined
from telemetry.positions p
where p.imei in (:'d1', :'d2', :'d3', :'d4', :'d5', :'d6', :'d7', :'d8')
order by p.imei, p.time desc;

select trips_written from trips.engine_apply(:'s1', '{}', :'t0'::timestamptz + interval '1 hour', 1, 3, '[]');
select trips_written from trips.engine_apply(:'s2', '{}', :'t0'::timestamptz + interval '1 hour', 1, 3, '[]');
select trips_written from trips.engine_apply(:'fresh', '{}', :'t0'::timestamptz + interval '1 hour', 1, 3, '[]');
select trips_written from trips.engine_apply(:'quarantined', '{}', :'t0'::timestamptz + interval '1 hour', 1, 3, '[]');
select trips_written from trips.engine_apply(:'caught', '{}', :'t0'::timestamptz + interval '2 hours', 2, 3, '[]');
select trips_written from trips.engine_apply(:'sold', '{}', :'t0'::timestamptz + interval '1 hour', 1, 3, '[]');
select trips_written from trips.engine_apply(:'suspended', '{}', :'t0'::timestamptz + interval '1 hour', 1, 3, '[]');
update trips.engine_states set updated_at = now() - interval '3 hours' where vehicle_id = :'s1';

create function pg_temp.alerts() returns integer language sql as $$
    select count(*)::integer from core.events e
    where e.type = 'security.alert' and e.payload ->> 'rule' = 'trip_engine_behind'
$$;
create function pg_temp.alerted() returns text language sql as $$
    select coalesce(string_agg(v.plate, ', ' order by v.plate), '')
    from trips.engine_states s join fleet.vehicles v on v.id = s.vehicle_id
    where s.behind_alerted_at is not null
$$;
create function pg_temp.run(p_behind_for interval default interval '30 minutes', p_limit integer default 100)
returns text language sql as $$
    select format('%s/%s/%s', raised, behind, cleared) from trips.job_engine_behind(p_behind_for, p_limit)
$$;

select tap.throws_hint($$select * from trips.job_engine_behind(interval '5 minutes')$$, 'RD400', 'window_invalid',
                       'a window under 10 minutes is refused');
select tap.throws_hint($$select * from trips.job_engine_behind(interval '25 hours')$$, 'RD400', 'window_invalid',
                       'and one over 24 hours');
select tap.throws_hint('select * from trips.job_engine_behind(null)', 'RD400', 'window_invalid', 'and a null one');
select tap.throws_hint($$select * from trips.job_engine_behind(interval '30 minutes', 0)$$, 'RD400', 'limit_invalid',
                       'a limit of 0 is refused');
select tap.throws_hint($$select * from trips.job_engine_behind(interval '30 minutes', 1001)$$, 'RD400',
                       'limit_invalid', 'and one above 1000');
select tap.throws_hint($$select * from trips.job_engine_behind(interval '30 minutes', null)$$, 'RD400',
                       'limit_invalid', 'and a null one');

create temp table scans_before as
    select coalesce(sum(seq_scan), 0) as seq, coalesce(sum(idx_scan), 0) as idx
    from pg_stat_xact_user_tables
    where relid in (select inhrelid from pg_inherits where inhparent = 'telemetry.positions'::regclass);
set enable_seqscan = off;
select is(pg_temp.run(interval '30 minutes', 1), '1/2/0',
          'two vehicles are behind; a limit of 1 raises one alert, for the oldest wait');
reset enable_seqscan;
select is((select coalesce(sum(seq_scan), 0) from pg_stat_xact_user_tables
           where relid in (select inhrelid from pg_inherits where inhparent = 'telemetry.positions'::regclass)),
          (select seq from scans_before), 'finding them never scans the positions table');
select ok((select coalesce(sum(idx_scan), 0) from pg_stat_xact_user_tables
           where relid in (select inhrelid from pg_inherits where inhparent = 'telemetry.positions'::regclass))
          > (select idx from scans_before), 'it probes the (imei, time) index instead');

select is(pg_temp.alerted(), 'KWB 001A', 'the vehicle waiting longest is marked alerted');
select is((select format('%s|%s|%s|%s|%s|%s|%s', e.aggregate, e.payload ->> 'severity', e.payload ->> 'subject',
                         e.payload ->> 'vehicle_id', e.payload ->> 'tenant_id', e.payload ->> 'engine_version',
                         (e.payload ->> 'waiting_since')::timestamptz = :'t0'::timestamptz + interval '2 hours')
           from core.events e where e.type = 'security.alert' and e.payload ->> 'rule' = 'trip_engine_behind'),
          format('security:trip_engine_behind|high|Trip engine behind on KWB 001A|%s|%s|3|t', :'s1', :'a'),
          'one high security alert names the vehicle, its tenant, its engine and when its waiting position came in');
select is((select (e.payload ->> 'cursor_at')::timestamptz from core.events e
           where e.type = 'security.alert' and e.payload ->> 'rule' = 'trip_engine_behind'),
          :'t0'::timestamptz + interval '1 hour', 'and where its cursor stands');
select is((select count(*)::integer from audit.log
           where what = 'security.alert' and meta ->> 'rule' = 'trip_engine_behind'
             and meta ->> 'vehicle_id' = :'s1'), 1, 'the alert is audited');
select is((select updated_at from trips.engine_states where vehicle_id = :'s1'), now() - interval '3 hours',
          'the engine state''s updated_at is untouched, so the work list keeps its order');

select is(pg_temp.run(interval '30 minutes', 1), '1/2/0', 'the next page raises the other vehicle');
select is(pg_temp.alerted(), 'KWB 001A, KWB 002A', 'which is marked alerted too');
select is(pg_temp.run(), '0/2/0', 'a stall already alerted raises nothing again');
select is(pg_temp.alerts(), 2, 'so there are two alerts, one per stall');
select is((select count(*)::integer from trips.engine_states where behind_alerted_at is not null), 2,
          'a fresh buffer, quarantined rows, a caught-up engine, a sold vehicle, a suspended tenant and an unserved vehicle are not behind');

select trips_written from trips.engine_apply(:'s1', '{}', :'t0'::timestamptz + interval '3 hours', 3, 3, '[]');
select is(pg_temp.run(), '0/1/1', 'an engine that caught up is cleared');
select is(pg_temp.alerted(), 'KWB 002A', 'and its mark is gone');

insert into telemetry.positions(imei, time, received_at, tenant_id, lat, lon, io, io_hash)
values (:'d1', :'t0'::timestamptz + interval '5 hours', now() - interval '1 hour', :'a', -1.3, 36.8, '{}',
        md5('{}')::uuid);
update telemetry.latest set time = :'t0'::timestamptz + interval '5 hours', received_at = now() - interval '1 hour'
where imei = :'d1';
select is(pg_temp.run(), '1/2/0', 'its next stall raises again');
select is(pg_temp.alerts(), 3, 'as a new alert');

set role rada_worker;
select lives_ok('select * from trips.job_engine_behind()', 'rada_worker can run it');
reset role;
set role rada_api;
select throws_ok('select * from trips.job_engine_behind()', '42501', null, 'rada_api cannot');
reset role;

select * from finish();
