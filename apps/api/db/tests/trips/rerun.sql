-- The late-records re-run (0051): telemetry.ingest_batch queueing a vehicle-day when it stores a record the live
-- engine's cursor has passed, and trips.rerun_work_list, rerun_window, rerun_positions and rerun_apply rebuilding that
-- window's closed trips with every fare, hand assignment and alert kept joined and the takings recomputed.
select plan(80);

select tap.mk_tenant('Rerun A') as a \gset
select tap.mk_tenant('Rerun B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select fleet.zone_upsert(:'owner_a', :'a', null, 'Town', -1.3, 36.8, 200, true);
select fleet.zone_set_publish(:'owner_a', :'a');

select (core.operating_day_bounds(core.operating_day(now()) - 1)).start_at + interval '2 hours' as t0 \gset
select core.operating_day(:'t0'::timestamptz) as day \gset
select set_config('tap.t0', :'t0', false);
select set_config('tap.day', :'day', false);

create function pg_temp.at(p interval) returns timestamptz language sql stable as $$
    select current_setting('tap.t0')::timestamptz + p
$$;
create function pg_temp.trip(p_vehicle uuid, p_from interval, p_to interval, p_taken integer default 0) returns uuid
language sql as $$
    insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, start_zone, end_zone,
                            operating_day, taken_cents)
    select v.tenant_id, v.id, case when p_to is null then 'live' else 'done' end, pg_temp.at(p_from), pg_temp.at(p_to),
           case when p_to is null then null else 'arrived' end, 'Town', case when p_to is null then null else 'Town' end,
           core.operating_day(pg_temp.at(p_from)), p_taken
    from fleet.vehicles v where v.id = p_vehicle
    returning id
$$;
create function pg_temp.pay(p_trip uuid, p_ref text, p_cents integer, p_at interval, p_state text default 'matched')
returns uuid language sql as $$
    insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id,
                                  trip_id, state)
    select t.tenant_id, p_ref, 'daraja_c2b', p_cents, pg_temp.at(p_at), core.operating_day(pg_temp.at(p_at)),
           t.vehicle_id, t.id, p_state
    from trips.trips t where t.id = p_trip
    returning id
$$;
create function pg_temp.loose(p_vehicle uuid, p_ref text, p_cents integer, p_at interval, p_reason text) returns uuid
language sql as $$
    insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day, vehicle_id,
                                  state, reason)
    select v.tenant_id, p_ref, 'daraja_c2b', p_cents, pg_temp.at(p_at), core.operating_day(pg_temp.at(p_at)), v.id,
           'unmatched', p_reason
    from fleet.vehicles v where v.id = p_vehicle
    returning id
$$;
create function pg_temp.done(p_id uuid, p_from interval, p_to interval) returns jsonb language sql stable as $$
    select jsonb_build_object('id', p_id, 'status', 'done', 'reason', 'arrived', 'start_zone', 'Town',
                              'end_zone', 'Town', 'started_at', pg_temp.at(p_from), 'ended_at', pg_temp.at(p_to),
                              'distance_m', 9000, 'duration_s', extract(epoch from p_to - p_from)::integer)
$$;
create function pg_temp.apply_sql(p_revision integer, p_trips jsonb, p_gone uuid[],
                                  p_from timestamptz default pg_temp.at('1 hour 40 minutes'),
                                  p_until timestamptz default pg_temp.at('4 hours'),
                                  p_stage interval default interval '10 minutes',
                                  p_excursions jsonb default '[]') returns text
language sql stable as $$
    select format('select * from trips.rerun_apply(%L, %L, %s, %L, %L, 2, %L, %L, %L, %L)', current_setting('tap.v1'),
                  current_setting('tap.day'), p_revision, p_from, p_until, p_trips, p_gone, p_stage, p_excursions)
$$;

select tap.luhn_imei('35400239613001') as di \gset
select tap.luhn_imei('35400239613002') as dq \gset
select tap.luhn_imei('35400239613003') as d1 \gset
select tap.luhn_imei('35400239613004') as dp1 \gset
select tap.luhn_imei('35400239613005') as dp2 \gset
select tap.mk_device(d, :'a') from unnest(array[:'di', :'dq', :'d1', :'dp1', :'dp2']) d;
update devices.devices set quarantined = true where imei = :'dq';

insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRR 001A') returning id as vi \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRR 002A') returning id as vq \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRR 003A') returning id as v1 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRR 004A') returning id as v2 \gset
insert into fleet.vehicles(tenant_id, plate) values (:'a', 'KRR 005A') returning id as vp \gset
insert into fleet.vehicles(tenant_id, plate) values (:'b', 'KRR 006A') returning id as vb \gset
select set_config('tap.v1', :'v1', false);

insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) values
    (:'a', :'vi', :'di', :'t0'::timestamptz - interval '1 day', null),
    (:'a', :'vq', :'dq', :'t0'::timestamptz - interval '1 day', null),
    (:'a', :'v1', :'d1', :'t0'::timestamptz - interval '1 day', null),
    (:'a', :'vp', :'dp1', :'t0'::timestamptz - interval '1 day', pg_temp.at('3 hours')),
    (:'a', :'vp', :'dp2', pg_temp.at('3 hours'), null);
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time, cursor_seq)
select v.id, v.tenant_id, pg_temp.at('5 hours'), 1 from fleet.vehicles v where v.id in (:'vi', :'vq', :'v1', :'v2', :'vb');

-- Queueing at ingest.
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'), jsonb_build_array(tap.rec(pg_temp.at('5 hours'))));
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'), jsonb_build_array(tap.rec(pg_temp.at('6 hours'))));
select is((select count(*) from trips.rerun_queue where vehicle_id = :'vi'), 0::bigint, 'records in order queue nothing');
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(pg_temp.at('5 hours 30 minutes'))));
select is((select count(*) from trips.rerun_queue where vehicle_id = :'vi'), 0::bigint,
          'a record behind the newest but past the cursor is left to the live engine');
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(pg_temp.at('5 hours'), -1.31)));
select is((select row(day, late_from, revision)::text from trips.rerun_queue where vehicle_id = :'vi'),
          row(:'day'::date, pg_temp.at('5 hours'), 1)::text,
          'a record at the cursor itself queues its day, since the engine reads only past its cursor');
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(pg_temp.at('3 hours')), tap.rec(pg_temp.at('2 hours'))));
select is((select row(late_from, revision)::text from trips.rerun_queue where vehicle_id = :'vi'),
          row(pg_temp.at('2 hours'), 2)::text, 'an earlier late batch moves late_from back and bumps the revision');
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'), jsonb_build_array(tap.rec(pg_temp.at('4 hours'))));
select is((select row(late_from, revision)::text from trips.rerun_queue where vehicle_id = :'vi'),
          row(pg_temp.at('2 hours'), 3)::text,
          'a later late batch keeps the earliest late_from but still bumps the revision, so an older window goes stale');
select * from telemetry.ingest_batch(:'di', 'tap:1', decode('0801', 'hex'), jsonb_build_array(tap.rec(pg_temp.at('4 hours'))));
select is((select revision from trips.rerun_queue where vehicle_id = :'vi'), 3, 'a resent batch that stores nothing leaves the row alone');
select * from telemetry.ingest_batch(:'dq', 'tap:2', decode('0801', 'hex'), jsonb_build_array(tap.rec(pg_temp.at('6 hours'))));
select * from telemetry.ingest_batch(:'dq', 'tap:2', decode('0801', 'hex'), jsonb_build_array(tap.rec(pg_temp.at('2 hours'))));
select is((select count(*) from trips.rerun_queue where vehicle_id = :'vq'), 0::bigint,
          'a quarantined device queues nothing, since its rows never reach the engine');

-- Positions across a device swap.
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, quarantined)
select x.imei, pg_temp.at(x.at), :'a', x.lat, 36.8, '{}', md5('{}')::uuid, x.quarantined
from (values (:'dp1', interval '1 hour', -1.3, false), (:'dp1', interval '2 hours', -1.3, false),
             (:'dp1', interval '2 hours', -1.31, false), (:'dp1', interval '3 hours 30 minutes', -1.3, false),
             (:'dp2', interval '2 hours 30 minutes', -1.3, false), (:'dp2', interval '3 hours 30 minutes', -1.3, false),
             (:'dp2', interval '3 hours 45 minutes', -1.3, true), (:'dp2', interval '4 hours', -1.3, false))
     as x(imei, at, lat, quarantined);
select is((select array_agg(p.imei || ' ' || extract(epoch from p.time - :'t0'::timestamptz)::integer order by p.time, p.seq)
           from trips.rerun_positions(:'vp', pg_temp.at('1 hour'), pg_temp.at('4 hours')) p),
          array[:'dp1' || ' 7200', :'dp1' || ' 7200', :'dp2' || ' 12600'],
          'positions come under the link in force at their time, inside the bounds, never quarantined');
select is((select count(*) from trips.rerun_positions(:'vp', pg_temp.at('1 hour'), pg_temp.at('4 hours'), 1)), 2::bigint,
          'a limit never splits a time group');
select is((select count(*) from trips.rerun_positions(:'vp', null, null)), 5::bigint, 'null bounds read the whole history');

-- The window under test: closed trips A, B before the late record, F, C, D, E inside it, and the open trip L.
select pg_temp.trip(:'v1', '0 hours', '40 minutes') as ta \gset
select pg_temp.trip(:'v1', '1 hour', '1 hour 40 minutes') as tb \gset
select pg_temp.trip(:'v1', '1 hour 45 minutes', '1 hour 50 minutes', 500) as tf \gset
select pg_temp.trip(:'v1', '2 hours 10 minutes', '2 hours 50 minutes', 700) as tc \gset
select pg_temp.trip(:'v1', '3 hours 10 minutes', '3 hours 30 minutes', 3000) as td \gset
select pg_temp.trip(:'v1', '3 hours 52 minutes', '3 hours 58 minutes', 1500) as te \gset
select pg_temp.trip(:'v1', '4 hours', null) as tl \gset
select pg_temp.pay(:'tf', 'RRP4', 500, '1 hour 47 minutes') as p4 \gset
select pg_temp.pay(:'tc', 'RRP5', 700, '2 hours 20 minutes') as p5 \gset
select pg_temp.pay(:'td', 'RRP1', 1000, '3 hours 20 minutes') as p1 \gset
select pg_temp.pay(:'td', 'RRP2', 2000, '3 hours 25 minutes', 'assigned') as p2 \gset
select pg_temp.pay(:'te', 'RRP3', 1500, '3 hours 55 minutes') as p3 \gset
insert into payments.assignments(tenant_id, payment_id, trip_id, vehicle_id, reason, by_user)
values (:'a', :'p2', :'td', :'v1', 'cash fare keyed in', :'owner_a');
insert into alerts.alerts(tenant_id, vehicle_id, trip_id, kind, severity, dedupe_key, title, operating_day)
values (:'a', :'v1', :'td', 'trip.test', 'info', 'rerun-d', 'On D', :'day') returning id as al1 \gset
insert into alerts.alerts(tenant_id, vehicle_id, trip_id, kind, severity, dedupe_key, title, operating_day)
values (:'a', :'v1', :'tf', 'trip.test', 'info', 'rerun-f', 'On F', :'day') returning id as al2 \gset
insert into trips.rerun_queue(vehicle_id, day, late_from, revision) values (:'v1', :'day', pg_temp.at('1 hour 42 minutes'), 4);

select pg_temp.trip(:'v2', '2 hours', null);
insert into trips.rerun_queue(vehicle_id, day, late_from) values (:'v2', :'day', pg_temp.at('3 hours'));
insert into trips.rerun_queue(vehicle_id, day, late_from) values (:'vb', :'day', pg_temp.at('2 hours'));

-- The work list.
select tap.throws_hint('select * from trips.rerun_work_list(0)', 'RD400', 'limit_invalid', 'a limit of 0 is refused');
select tap.throws_hint($$select * from trips.rerun_work_list(10, interval '2 hours')$$, 'RD400', 'settle_invalid',
                       'a settle time over an hour is refused');
select is((select count(*) from trips.rerun_work_list(100)), 0::bigint, 'rows touched just now rest for the settle time');
select ok(exists(select 1 from trips.rerun_work_list(100, interval '0') w
                 where w.vehicle_id = :'v1' and w.late_from = pg_temp.at('1 hour 42 minutes')),
          'a late record before the open trip is listed');
select ok(exists(select 1 from trips.rerun_work_list(100, interval '0') w where w.vehicle_id = :'vi'),
          'and one on a vehicle with no open trip, once its cursor is past the record');
select ok(not exists(select 1 from trips.rerun_work_list(100, interval '0') w where w.vehicle_id = :'v2'),
          'a late record inside the open trip waits for that trip to close');
update trips.rerun_queue set queued_at = now() - interval '2 hours' where vehicle_id = :'v1';
update trips.rerun_queue set queued_at = now() - interval '1 hour' where vehicle_id = :'vi';
select is((select w.vehicle_id from trips.rerun_work_list(1, interval '0') w), :'v1'::uuid,
          'the oldest queued row is listed first');
select row(q.late_from, q.revision, q.touched_at)::text as q_kept from trips.rerun_queue q where q.vehicle_id = :'v1' \gset
set role rada_worker;
select lives_ok(format('select trips.rerun_attempt_failed(%L, %L)', :'v1', :'day'), 'the worker sets a failed row aside');
select lives_ok(format('select trips.rerun_attempt_failed(%L, %L)', :'v1', :'day'::date + 1),
                'a row already gone is no error');
reset role;
select is((select w.vehicle_id from trips.rerun_work_list(1, interval '0') w), :'vi'::uuid,
          'a row whose re-run failed goes to the back of the list');
select is((select row(q.late_from, q.revision, q.touched_at)::text from trips.rerun_queue q where q.vehicle_id = :'v1'),
          :'q_kept', 'its late record, revision and settle time are kept');
select is((select count(*) from trips.rerun_queue q where q.vehicle_id = :'v1' and q.day = :'day'::date + 1), 0::bigint,
          'and a row already gone stays gone');

-- The window.
select tap.throws_hint(format('select * from trips.rerun_window(%L, %L)', gen_random_uuid(), :'day'),
                       'RD404', 'vehicle_not_found', 'an unknown vehicle is refused');
select tap.throws_hint(format('select * from trips.rerun_window(%L, %L)', :'v1', :'day'::date + 1),
                       'RD404', 'rerun_none', 'so is a day with nothing queued');
select tap.throws_hint(format('select * from trips.rerun_window(%L, %L)', :'v2', :'day'),
                       'RD409', 'rerun_not_ready', 'a late record inside the open trip is not ready');
select tap.throws_hint(format('select * from trips.rerun_window(%L, %L)', :'vb', :'day'),
                       'RD409', 'zones_unpublished', 'the rebuild needs published zones');
set role rada_worker;
select * from trips.rerun_window(:'v1', :'day') \gset w_
reset role;
select is(:'w_imei'::text, :'d1'::text, 'the window reads the tracker linked at the late record');
select is(:'w_from_at'::timestamptz, pg_temp.at('1 hour 40 minutes'), 'it starts at the end of the trip before the late record');
select is(:'w_until'::timestamptz, pg_temp.at('4 hours'), 'and stops at the start of the open trip');
select is(:'w_revision'::integer, 4, 'it carries the queue revision for the apply');
select is(:'w_zone_set_version'::integer, (select z.version from fleet.zone_set_for_engine(:'a') z),
          'and the newest published zones');
select is(:'w_trips'::jsonb,
          (select jsonb_agg(jsonb_build_object('id', t.id, 'started_at', trips.iso_utc(t.started_at),
                                               'ended_at', trips.iso_utc(t.ended_at)) order by t.started_at)
           from trips.trips t where t.id in (:'tf', :'tc', :'td', :'te')),
          'it lists every stored closed trip inside it, in start order, with its start and end');
select is((select row(w.from_at, w.until, w.trips)::text from trips.rerun_window(:'vi', :'day') w),
          row((core.operating_day_bounds(:'day')).start_at, pg_temp.at('5 hours') + interval '1 microsecond',
              '[]'::jsonb)::text,
          'with no trip before it the window starts at the operating day, and with no open trip it ends just past the cursor');
update trips.rerun_queue set late_from = pg_temp.at('1 hour 20 minutes') where vehicle_id = :'v1';
select is((select w.from_at from trips.rerun_window(:'v1', :'day') w), pg_temp.at('40 minutes'),
          'a late record inside a closed trip starts the window at the end of the trip before that one');
update trips.rerun_queue set late_from = pg_temp.at('1 hour 42 minutes') where vehicle_id = :'v1';
update trips.trips set status = 'short', close_reason = 'gap' where id = :'tb';
select is((select row(w.from_at, w.trips -> 0 ->> 'id')::text from trips.rerun_window(:'v1', :'day') w),
          row(pg_temp.at('40 minutes'), :'tb'::text)::text,
          'a trip a gap closed is stepped past to the quiet end before it, and is rebuilt');
update trips.trips set close_reason = 'stale', stale_close = true where id = :'tb';
select is((select w.from_at from trips.rerun_window(:'v1', :'day') w), pg_temp.at('40 minutes'), 'so is a stale close');
update trips.trips set status = 'done', close_reason = 'long_stop', stale_close = false where id = :'tb';
select is((select w.from_at from trips.rerun_window(:'v1', :'day') w), pg_temp.at('1 hour 40 minutes'),
          'any other close is a quiet end');
update trips.trips set status = 'short', close_reason = 'gap' where id in (:'ta', :'tb');
select is((select row(w.from_at, w.trips -> 0 ->> 'id', w.trips -> 1 ->> 'id')::text
           from trips.rerun_window(:'v1', :'day') w),
          row((core.operating_day_bounds(:'day')).start_at, :'ta'::text, :'tb'::text)::text,
          'with no quiet end that day the window starts at the operating day');
update trips.trips set status = 'done', close_reason = 'arrived' where id in (:'ta', :'tb');
select pg_temp.trip(:'vi', '-5 hours', '-4 hours') as tq \gset
select pg_temp.trip(:'vi', '-3 hours', '-1 hour') as tg \gset
update trips.trips set status = 'short', close_reason = 'gap' where id = :'tg';
select is((select row(w.from_at, jsonb_array_length(w.trips), w.trips -> 0 ->> 'id')::text
           from trips.rerun_window(:'vi', :'day') w),
          row(pg_temp.at('-4 hours'), 1, :'tg'::text)::text,
          'a gap trip across the day''s start steps back to the quiet end the day before, never into the trip');
delete from trips.trips where id = :'tq';
select is((select w.from_at from trips.rerun_window(:'vi', :'day') w), pg_temp.at('-1 hour'),
          'with no quiet end in reach it starts at the end of the latest trip before the late record');
delete from trips.trips where id = :'tg';

-- Refusals, each with nothing written.
select jsonb_build_array(pg_temp.done(:'tc', '2 hours 10 minutes', '2 hours 55 minutes')
                             || jsonb_build_object('arrival_odometer_m', 7000, 'events', jsonb_build_array(
                                    jsonb_build_object('type', 'arrived', 'at', pg_temp.at('2 hours 55 minutes')))),
                         pg_temp.done(null, '3 hours 5 minutes', '3 hours 50 minutes')
                             || jsonb_build_object('km_source', 'gps')) as rebuilt \gset
select array[:'tf', :'td', :'te']::uuid[] as gone \gset
select tap.throws_hint(format('select * from trips.rerun_apply(%L, %L, 4, %L, %L, 2, %L, %L)', gen_random_uuid(), :'day',
                              :'w_from_at', :'w_until', :'rebuilt', :'gone'),
                       'RD404', 'vehicle_not_found', 'the apply refuses an unknown vehicle');
select tap.throws_hint(pg_temp.apply_sql(4, :'rebuilt', :'gone', pg_temp.at('4 hours')),
                       'RD400', 'window_invalid', 'a window with no length');
select tap.throws_hint(pg_temp.apply_sql(4, :'rebuilt', :'gone', p_stage => interval '0'),
                       'RD400', 'stage_invalid', 'a stage window under a minute');
select tap.throws_hint(pg_temp.apply_sql(4, '{}', :'gone'), 'RD400', 'trips_invalid', 'trips that are not an array');
select tap.throws_hint(pg_temp.apply_sql(3, :'rebuilt', :'gone'), 'RD409', 'rerun_stale',
                       'a window built before a later late batch');
select tap.throws_hint(pg_temp.apply_sql(4, :'rebuilt', :'gone', p_until => pg_temp.at('4 hours 30 minutes')),
                       'RD409', 'engine_moved', 'a window reaching into the open trip');
select tap.throws_hint(pg_temp.apply_sql(4, :'rebuilt', array[:'tf', :'td']::uuid[]), 'RD409', 'rerun_stale',
                       'kept and gone trips that miss a stored one');
select tap.throws_hint(pg_temp.apply_sql(4, jsonb_build_array(pg_temp.done(:'tc', '2 hours 10 minutes', '2 hours 55 minutes'),
                                                              pg_temp.done(null, '3 hours 5 minutes', '4 hours 10 minutes')),
                                         :'gone'),
                       'RD409', 'outside_window', 'a rebuilt trip ending past the window');
select tap.throws_hint(pg_temp.apply_sql(4, jsonb_build_array(pg_temp.done(null, '1 hour 40 minutes', '1 hour 44 minutes')),
                                         array[:'tf', :'tc', :'td', :'te']::uuid[]),
                       'RD409', 'outside_window', 'a rebuilt trip starting at the window''s start');
select tap.throws_hint(pg_temp.apply_sql(4, jsonb_build_array(pg_temp.done(:'tc', '3 hours 10 minutes', '3 hours 50 minutes')),
                                         :'gone'),
                       'RD409', 'rerun_stale', 'a kept trip moved onto a gone trip''s start, never a unique-key error');
select tap.throws_hint(pg_temp.apply_sql(4, jsonb_build_array(pg_temp.done(:'tc', '2 hours 10 minutes', '2 hours 55 minutes'),
                                                              pg_temp.done(null, '3 hours 10 minutes', '3 hours 50 minutes')),
                                         :'gone'),
                       'RD409', 'rerun_stale', 'a new trip at a stored trip''s start, which must keep its id instead');
select tap.throws_hint(pg_temp.apply_sql(4, jsonb_build_array(pg_temp.done(:'tc', '2 hours 10 minutes', '2 hours 5 minutes')),
                                         :'gone'),
                       'RD400', 'trip_times_invalid', 'a trip ending before it starts');
select tap.throws_hint(pg_temp.apply_sql(4, :'rebuilt', :'gone', p_excursions => jsonb_build_array(jsonb_build_object(
                           'zone', 'Town', 'exited_at', pg_temp.at('1 hour 40 minutes'), 'returned_at', pg_temp.at('2 hours'),
                           'distance_m', 800))),
                       'RD409', 'outside_window', 'an excursion leaving at the window''s start');
select is((select row((select revision from trips.rerun_queue where vehicle_id = :'v1'),
                      (select count(*) from trips.trips where vehicle_id = :'v1'),
                      (select count(*) from audit.log where what = 'trips.rerun_applied'))::text),
          row(4, 7::bigint, 0::bigint)::text, 'refused calls change nothing');

-- The apply.
insert into trips.excursions(vehicle_id, tenant_id, zone, exited_at, returned_at, distance_m, engine_version)
values (:'v1', :'a', 'Town', pg_temp.at('1 hour'), pg_temp.at('1 hour 10 minutes'), 500, 1),
       (:'v1', :'a', 'Town', pg_temp.at('2 hours'), pg_temp.at('2 hours 5 minutes'), 600, 1);
insert into trips.trip_checkpoints(trip_id, tenant_id, idx, lat, lon, passed_at, counted)
values (:'tc', :'a', 1, -1.28, 36.81, pg_temp.at('2 hours 20 minutes'), true), (:'tc', :'a', 2, -1.29, 36.82, null, false);
select pg_temp.loose(:'v1', 'RRU1', 400, '3 hours 40 minutes', 'no trip data for that time') as u1 \gset
select pg_temp.loose(:'v1', 'RRU2', 250, '3 hours', 'no trip around that time') as u2 \gset
select pg_temp.loose(:'v1', 'RRU3', 300, '1 hour 30 minutes', 'no trip around that time') as u3 \gset
select pg_temp.loose(:'v1', 'RRU4', 350, '1 hour 55 minutes', 'no trip around that time') as u4 \gset
select pg_temp.loose(:'v2', 'RRU5', 450, '3 hours 40 minutes', 'no trip around that time') as u5 \gset
set role rada_worker;
select * from trips.rerun_apply(:'v1', :'day', 4, :'w_from_at', :'w_until', 2, :'rebuilt', :'gone', interval '10 minutes',
                                jsonb_build_array(jsonb_build_object('zone', 'Town', 'exited_at', pg_temp.at('3 hours 52 minutes'),
                                                                     'returned_at', null, 'distance_m', 300))) \gset r_
reset role;
select id as tn from trips.trips where vehicle_id = :'v1' and started_at = pg_temp.at('3 hours 5 minutes') \gset
select is(array[:'r_written', :'r_deleted', :'r_kept_referenced', :'r_rematched', :'r_unmatched', :'r_moved']::integer[],
          array[2, 2, 1, 4, 1, 1],
          'two trips written, two gone ones deleted, one kept for an alert, four fares placed, one unmatched, one moved');
select is((select row(t.id, t.ended_at, t.engine_version)::text from trips.trips t
           where t.vehicle_id = :'v1' and t.started_at = pg_temp.at('2 hours 10 minutes')),
          row(:'tc'::uuid, pg_temp.at('2 hours 55 minutes'), 2)::text, 'a kept trip is updated in place, its id and start unchanged');
select is((select array_agg(row(t.id, t.arrival_odometer_m, t.km_source,
                                (select count(*) from trips.trip_events e where e.trip_id = t.id))::text order by t.started_at)
           from trips.trips t where t.id in (:'tc', :'tn')),
          array[row(:'tc'::uuid, 7000, null::text, 1)::text, row(:'tn'::uuid, null::bigint, 'gps', 0)::text],
          'kept and new trips both get their details and events');
select is((select count(*) from trips.trip_checkpoints where trip_id = :'tc'), 0::bigint,
          'a re-run clears the checkpoints a rebuilt trip no longer carries');
select is((select array_agg(row(e.exited_at, e.returned_at, e.distance_m, e.engine_version)::text order by e.exited_at)
           from trips.excursions e where e.vehicle_id = :'v1'),
          array[row(pg_temp.at('1 hour'), pg_temp.at('1 hour 10 minutes'), 500, 1)::text,
                row(pg_temp.at('3 hours 52 minutes'), null::timestamptz, 300, 2)::text],
          'the window''s excursions are replaced by the rebuilt ones, and one before the window stays');
select is((select count(*) from trips.trips where id in (:'td', :'te')), 0::bigint, 'gone trips nothing points at are deleted');
select ok(exists(select 1 from trips.trips where id = :'tf'),
          'a gone trip an alert still points at, with no rebuilt trip over it, is kept');
select is((select trip_id from payments.payments where id = :'p1'), :'tn'::uuid,
          'a fare matched to a gone trip goes to the rebuilt trip in progress at its time');
select is((select trip_id from payments.payments where id = :'p3'), :'tl'::uuid,
          'one paid at the stage just before the open trip departs goes to that trip');
select is((select row(state, trip_id, reason)::text from payments.payments where id = :'p4'),
          row('unmatched', null::uuid, 'no trip around that time')::text,
          'one with no trip around it is left unmatched with the inbox''s reason');
select is((select array_agg(row(state, trip_id, reason)::text order by trans_time) from payments.payments
           where id in (:'u1', :'u2')),
          array[row('matched', :'tn'::uuid, null::text)::text, row('matched', :'tn'::uuid, null::text)::text],
          'fares left unmatched because the trip came late are matched to it, inside it or paid at the stage before it');
select is((select array_agg(row(state, trip_id, reason)::text order by trans_time) from payments.payments
           where id in (:'u3', :'u4', :'u5')),
          array[row('unmatched', null::uuid, 'no trip around that time')::text,
                row('unmatched', null::uuid, 'no trip around that time')::text,
                row('unmatched', null::uuid, 'no trip around that time')::text],
          'unmatched fares before the window, with no rebuilt trip around them, or on another vehicle stay as they were');
select is((select row(state, trip_id)::text from payments.payments where id = :'p2'), row('assigned', :'tn'::uuid)::text,
          'a hand-assigned fare moves to the rebuilt trip over its gone one');
select is((select trip_id from payments.assignments where payment_id = :'p2'), :'tn'::uuid,
          'and its assignment row moves with it, so no ghost trip stays behind');
select is((select trip_id from alerts.alerts where id = :'al1'), :'tn'::uuid, 'an alert on a covered trip moves too');
select is((select trip_id from alerts.alerts where id = :'al2'), :'tf'::uuid, 'and one with no cover stays');
select is((select count(*) from trips.trips t
           where t.vehicle_id = :'v1'
             and coalesce(t.taken_cents, 0) <> coalesce((select sum(p.amount_cents) from payments.payments p
                                                         where p.trip_id = t.id and p.state in ('matched', 'assigned')), 0)),
          0::bigint, 'every trip''s takings equal its matched and assigned fares again');
select is((select array_agg(t.taken_cents order by t.started_at) from trips.trips t where t.id in (:'tf', :'tc', :'tn', :'tl')),
          array[0, 700, 3650, 1500], 'the fares'' trips carry them, and the trip a fare left drops to nothing');
select is((select count(*) from trips.rerun_queue where vehicle_id = :'v1'), 0::bigint, 'the queue row is cleared');
select is((select row(count(*), max(actor::text), max(meta ->> 'written'), max(meta ->> 'moved'),
                      max(meta ->> 'from_unmatched'), max(meta ->> 'excursions'))::text
           from audit.log where what = 'trips.rerun_applied' and tenant = :'a'),
          row(1::bigint, null::text, '2', '1', '2', '1')::text,
          'one audit row on the machine path records the window''s counts, with the fares placed from unmatched');
select tap.throws_hint(pg_temp.apply_sql(4, :'rebuilt', :'gone'), 'RD409', 'rerun_stale',
                       'the same window applied twice is refused the second time');
select is((select cursor_time from trips.engine_states where vehicle_id = :'v1'), pg_temp.at('5 hours'),
          'the live engine''s cursor is untouched');

-- Kept trips that move: C to 2h00-2h25, leaving its 2h45 fare, and N to 2h50-3h50.
select pg_temp.pay(:'tc', 'RRP6', 900, '2 hours 45 minutes') as p6 \gset
update trips.trips set taken_cents = 1600 where id = :'tc';
insert into trips.rerun_queue(vehicle_id, day, late_from) values (:'v1', :'day', pg_temp.at('2 hours'));
select * from trips.rerun_apply(:'v1', :'day', 1, pg_temp.at('1 hour 40 minutes'), pg_temp.at('4 hours'), 2,
                                jsonb_build_array(pg_temp.done(:'tc', '2 hours', '2 hours 25 minutes'),
                                                  pg_temp.done(:'tn', '2 hours 50 minutes', '3 hours 50 minutes')),
                                array[:'tf']::uuid[], interval '10 minutes') \gset m_
select is(array[:'m_written', :'m_deleted', :'m_kept_referenced', :'m_rematched', :'m_unmatched', :'m_moved']::integer[],
          array[2, 0, 1, 2, 0, 0], 'two kept trips moved, the fare one left placed again and a loose one placed');
select is((select array_agg(row(t.id, t.started_at, t.ended_at, t.operating_day)::text order by t.started_at)
           from trips.trips t where t.id in (:'tc', :'tn')),
          array[row(:'tc'::uuid, pg_temp.at('2 hours'), pg_temp.at('2 hours 25 minutes'), :'day'::date)::text,
                row(:'tn'::uuid, pg_temp.at('2 hours 50 minutes'), pg_temp.at('3 hours 50 minutes'), :'day'::date)::text],
          'a kept trip moves in place: its id kept, its start and end the rebuilt ones');
select is((select array_agg(row(p.id, p.state, p.trip_id)::text order by p.trans_time) from payments.payments p
           where p.id in (:'u4', :'p5', :'p6', :'u2')),
          array[row(:'u4'::uuid, 'matched', :'tc'::uuid)::text, row(:'p5'::uuid, 'matched', :'tc'::uuid)::text,
                row(:'p6'::uuid, 'matched', :'tn'::uuid)::text, row(:'u2'::uuid, 'matched', :'tn'::uuid)::text],
          'only a fare the move leaves outside its trip is placed again, here at the stage before the next one');
select is((select array_agg(t.taken_cents order by t.started_at) from trips.trips t where t.id in (:'tc', :'tn')),
          array[1050, 4550], 'and both trips'' takings follow their fares');

select * from finish();
