-- The back-fill (0057): trips.rerun_back_fill and a new thresholds version queueing the last days of every fitted
-- vehicle for the re-run, each window ending with its day, and a late record making its day run to now again.
select plan(28);

select tap.mk_user('staff', 'super') as sup \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_tenant('Back-fill A') as a \gset
select tap.mk_tenant('Back-fill B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select fleet.zone_upsert(:'owner_a', :'a', null, 'Town', -1.3, 36.8, 200, true);
select fleet.zone_set_publish(:'owner_a', :'a');

select core.operating_day(now()) as today \gset
select set_config('tap.today', :'today', false);
create function pg_temp.day_start(p_back integer) returns timestamptz language sql stable as $$
    select (core.operating_day_bounds(current_setting('tap.today')::date - p_back)).start_at
$$;
create function pg_temp.day_end(p_back integer) returns timestamptz language sql stable as $$
    select (core.operating_day_bounds(current_setting('tap.today')::date - p_back)).end_at
$$;
create function pg_temp.trip(p_vehicle uuid, p_from timestamptz, p_to timestamptz) returns uuid language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, start_zone, end_zone,
                            operating_day)
    select v.tenant_id, v.id, 'done', p_from, p_to, 'arrived', 'Town', 'Town', core.operating_day(p_from)
    from fleet.vehicles v where v.id = p_vehicle
    returning id
$$;

select tap.luhn_imei('35400239614001') as df \gset
select tap.luhn_imei('35400239614002') as dl \gset
select tap.luhn_imei('35400239614003') as ds \gset
select tap.luhn_imei('35400239614004') as db \gset
select tap.luhn_imei('35400239614005') as dn \gset
select tap.mk_device(d, :'a') from unnest(array[:'df', :'dl', :'ds', :'dn']) d;
select tap.mk_device(:'db', :'b');

insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KBF 001A') returning id as vf \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KBF 002A') returning id as vl \gset
insert into fleet.vehicles(tenant_id, plate, status) values (:'a', 'KBF 003A', 'sold') returning id as vs \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KBF 004A') returning id as vb \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KBF 005A') returning id as vn \gset
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'vf', :'df', pg_temp.day_start(40), null),
    (:'a', :'vl', :'dl', pg_temp.day_start(9) + interval '2 hours', null),
    (:'a', :'vs', :'ds', pg_temp.day_start(40), null),
    (:'b', :'vb', :'db', pg_temp.day_start(40), null),
    (:'a', :'vn', :'dn', pg_temp.day_start(40), null);
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time, cursor_seq)
select v.id, v.tenant_id, now(), 1 from fleet.vehicles v where v.id in (:'vf', :'vl', :'vs', :'vb');
update tenancy.tenants set status = 'suspended' where id = :'b';
insert into trips.rerun_queue(vehicle_id, day, late_from, queued_at)
values (:'vf', :'today'::date - 3, pg_temp.day_start(3) + interval '5 hours', now() - interval '1 hour');

-- Who may, and how many days.
select tap.throws_hint(format('select trips.rerun_back_fill(%L)', :'ops'), 'RD403', 'permission_denied',
                       'ops staff cannot back-fill');
select tap.throws_hint(format('select trips.rerun_back_fill(%L)', :'owner_a'), 'RD403', 'not_staff',
                       'an owner cannot back-fill');
select tap.throws_hint(format('select trips.rerun_back_fill(%L, 0)', :'sup'), 'RD400', 'days_invalid',
                       'zero days is refused');
select tap.throws_hint(format('select trips.rerun_back_fill(%L, 61)', :'sup'), 'RD400', 'days_invalid',
                       'more than 60 days is refused');
select tap.throws_hint(format('select trips.rerun_back_fill(%L, null)', :'sup'), 'RD400', 'days_invalid',
                       'null days is refused');

-- The first back-fill.
select trips.rerun_back_fill(:'sup') as n1 \gset
select is(:'n1'::bigint, (select count(*) from trips.rerun_queue), 'it returns every row it queued or bumped');
select is(array(select q.day from trips.rerun_queue q where q.vehicle_id = :'vf' order by q.day),
          array(select :'today'::date - k from generate_series(27, 0, -1) k),
          'a fitted vehicle has its last 28 operating days queued, today included');
select is(array(select q.day from trips.rerun_queue q where q.vehicle_id = :'vf' and not q.day_bounded),
          array[:'today'::date - 3], 'each is bounded to its day but the one a late record queued');
select is((select row(q.late_from, q.revision, q.queued_at, q.day_bounded)::text
           from trips.rerun_queue q where q.vehicle_id = :'vf' and q.day = :'today'::date - 3),
          row(pg_temp.day_start(3), 2, now() - interval '1 hour', false)::text,
          'the late record''s row keeps its queued_at and runs to now, from the earlier late_from, a revision on');
select is((select row(count(*), min(q.day), min(q.late_from))::text from trips.rerun_queue q where q.vehicle_id = :'vl'),
          row(10, :'today'::date - 9, pg_temp.day_start(9) + interval '2 hours')::text,
          'no day before the device link, and the link''s first day from the link''s start');
select is((select count(*) from trips.rerun_queue q where q.vehicle_id in (:'vs', :'vb', :'vn')), 0::bigint,
          'nothing for a sold vehicle, a suspended owner or a vehicle the engine has not run');
select is((select meta from audit.log where what = 'trips.rerun_back_fill' order by id desc limit 1),
          jsonb_build_object('days', 28, 'rows', :n1), 'audited with the days and the rows');

-- A second back-fill.
create temp table q1 as select * from trips.rerun_queue;
select is(trips.rerun_back_fill(:'sup'), :n1, 'a second back-fill touches the same rows');
select is((select count(*) from trips.rerun_queue q join q1 using (vehicle_id, day)
           where q.revision = q1.revision + 1 and q.queued_at = q1.queued_at and q.late_from = q1.late_from
             and q.day_bounded = q1.day_bounded),
          (select count(*) from trips.rerun_queue),
          'and adds none: each row a revision on, its queued_at, late_from and bound kept');

-- The windows.
select pg_temp.trip(:'vf', pg_temp.day_start(4) + interval '5 hours', pg_temp.day_start(4) + interval '6 hours') as t1 \gset
select pg_temp.trip(:'vf', pg_temp.day_end(4) - interval '30 minutes', pg_temp.day_end(4) + interval '20 minutes') as t2 \gset
select pg_temp.trip(:'vf', pg_temp.day_end(4) + interval '1 hour', pg_temp.day_end(4) + interval '2 hours');
select is((select w.until from trips.rerun_window(:'vf', :'today'::date - 5) w), pg_temp.day_end(5),
          'a bounded day''s window ends with the day');
select is((select w.until from trips.rerun_window(:'vf', :'today'::date - 4) w),
          pg_temp.day_end(4) + interval '20 minutes', 'or with the stored trip running over the day''s end');
select is((select array(select x ->> 'id' from jsonb_array_elements(w.trips) x)
           from trips.rerun_window(:'vf', :'today'::date - 4) w),
          array[:'t1', :'t2'], 'and lists no stored trip past its end');
select is((select w.until from trips.rerun_window(:'vf', :'today') w), now() + interval '1 microsecond',
          'today''s window ends where the live engine is');
select is((select w.until from trips.rerun_window(:'vf', :'today'::date - 3) w), now() + interval '1 microsecond',
          'an unbounded day''s window runs to the live engine, as before');

-- A late record on a bounded day.
select * from telemetry.ingest_batch(:'df', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '1 minute')));
select * from telemetry.ingest_batch(:'df', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(pg_temp.day_start(6) + interval '3 hours')));
select is((select row(q.late_from, q.revision, q.day_bounded)::text
           from trips.rerun_queue q where q.vehicle_id = :'vf' and q.day = :'today'::date - 6),
          row(pg_temp.day_start(6), 3, false)::text,
          'a late record on a back-filled day makes it run to now, a revision on');

-- A new thresholds version.
delete from trips.rerun_queue;
select (trips.thresholds_active()).version as tv \gset
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, %s, '{"min_sats": 5}')$$, :'sup', :tv + 1),
                       'RD409', 'thresholds_stale', 'a stale change is refused');
select is((select count(*) from trips.rerun_queue), 0::bigint, 'and queues nothing');
select is((select changed from trips.thresholds_set(:'sup', :tv, jsonb_build_object(
               'min_sats', (trips.thresholds_active()).min_sats))), false, 'a change to the values in force');
select is((select count(*) from trips.rerun_queue), 0::bigint, 'queues nothing');
select is((select changed from trips.thresholds_set(:'sup', :tv, jsonb_build_object(
               'min_sats', (trips.thresholds_active()).min_sats + 1))), true, 'a real change');
select is((select row(count(*) filter (where q.vehicle_id = :'vf' and q.day_bounded),
                      (select (meta ->> 'requeued')::bigint from audit.log
                       where what = 'trips.thresholds_set' order by id desc limit 1) = count(*))::text
           from trips.rerun_queue q),
          row(28, true)::text, 'queues the last 28 days of every fitted vehicle, and its audit row says how many');

-- The chain heal: a bounded rebuild whose last trip the window's end cut short queues the next day again.
create function pg_temp.rebuilt(p_from timestamptz, p_to timestamptz, p_reason text) returns jsonb language sql stable as $$
    select jsonb_build_object('id', null, 'status', case when p_reason = 'arrived' then 'done' else 'short' end,
                              'reason', p_reason,
                              'reasons', case when p_reason = 'arrived' then '[]'::jsonb else jsonb_build_array(p_reason) end,
                              'start_zone', 'Town', 'end_zone', 'Town', 'started_at', p_from, 'ended_at', p_to, 'distance_m', 9000,
                              'duration_s', extract(epoch from p_to - p_from)::integer)
$$;
select w.from_at as w7_from, w.until as w7_until, w.revision as w7_rev
from trips.rerun_window(:'vf', :'today'::date - 7) w \gset
select * from trips.rerun_apply(:'vf', :'today'::date - 7, :w7_rev, :'w7_from', :'w7_until', 2, '[]', '{}') \gset r7_
select w.from_at as w8_from, w.until as w8_until, w.revision as w8_rev
from trips.rerun_window(:'vf', :'today'::date - 8) w \gset
select * from trips.rerun_apply(:'vf', :'today'::date - 8, :w8_rev, :'w8_from', :'w8_until', 2,
    jsonb_build_array(pg_temp.rebuilt(pg_temp.day_end(8) - interval '40 minutes', pg_temp.day_end(8) - interval '10 minutes',
                                      'gap')), '{}') \gset r8_
select is((select row(q.late_from, q.revision, q.day_bounded)::text
           from trips.rerun_queue q where q.vehicle_id = :'vf' and q.day = :'today'::date - 7),
          row(pg_temp.day_end(8) - interval '40 minutes', 1, true)::text,
          'a day rebuilt after the next one, its last trip cut as gap, queues the next day again from that trip''s start');
select w.from_at as w6_from, w.until as w6_until, w.revision as w6_rev
from trips.rerun_window(:'vf', :'today'::date - 6) w \gset
select * from trips.rerun_apply(:'vf', :'today'::date - 6, :w6_rev, :'w6_from', :'w6_until', 2,
    jsonb_build_array(pg_temp.rebuilt(pg_temp.day_start(6) + interval '1 hour', pg_temp.day_start(6) + interval '2 hours',
                                      'arrived')), '{}') \gset r6_
select is((select row(q.late_from, q.revision, q.day_bounded)::text
           from trips.rerun_queue q where q.vehicle_id = :'vf' and q.day = :'today'::date - 5),
          row(pg_temp.day_start(5), 1, true)::text, 'a day whose last trip arrived leaves the next day as it was');

select * from finish();
