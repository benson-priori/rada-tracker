-- The durable side of the trip engine: the state and cursor, the one-transaction batch, trip identity on
-- (vehicle, started_at), the owner's reads, and the two worker jobs.
select plan(64);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as member_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'a', :'member_a', 'member', array['KDA 001A']);
select tap.luhn_imei('35400239611100') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDA 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 001A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 002A', null)).id as v2 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id = :'v1';
select date_trunc('hour', now()) - interval '3 hours' as t1 \gset
select date_trunc('hour', now()) - interval '1 hour' as t2 \gset

select is((select count(*) from trips.engine_state_get(:'v1')), 0::bigint, 'a vehicle the engine has never seen has no state');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 1, 1, %L)', gen_random_uuid(), '{}', '[]'),
                       'RD404', 'vehicle_not_found', 'a batch for an unknown vehicle is refused');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 1, 1, %L)', :'v1', '[1,2]', '[]'),
                       'RD400', 'state_invalid', 'the state must be an object');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 1, 1, %L)', :'v1', '{}',
                              '[{"started_at": "2026-10-17T06:00:00+00:00", "status": "cruising"}]'),
                       'RD400', 'trips_invalid', 'a trip needs a known status');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 1, 1, %L)', :'v1', '{}',
                              format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived", "route_key": "a-b"}]',
                                     :'t2'::timestamptz, :'t1'::timestamptz)),
                       'RD400', 'trip_times_invalid', 'a trip cannot end before it starts');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 1, 1, %L)', :'v1', '{}',
                              format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "route_key": "a-b"}]',
                                     :'t1'::timestamptz, :'t2'::timestamptz)),
                       'RD400', 'trips_invalid', 'a closed trip without a reason is refused');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 1, 1, %L)', :'v1', '{}',
                              format('[{"started_at": "%s", "ended_at": "%s", "status": "short", "reason": "stale", "route_key": "a-b"}]',
                                     :'t1'::timestamptz, :'t2'::timestamptz)),
                       'RD400', 'trips_invalid', 'stale is the job''s reason, not the engine''s');

select is((select trips_written from trips.engine_apply(:'v1', '{"phase": "moving"}', :'t1'::timestamptz + interval '10 minutes', 10, 1,
                   format('[{"started_at": "%s", "status": "live", "route_key": "githurai-kencom", "zone_set_version": 1}]', :'t1'::timestamptz)::jsonb)),
          1, 'a live trip is written');
select is((select state ->> 'phase' from trips.engine_state_get(:'v1')), 'moving', 'the engine state comes back');
select ok((select live_trip is not null from trips.engine_state_get(:'v1')), 'and the open trip with it');
select is((select live_trip ->> 'started_at' from trips.engine_state_get(:'v1')), trips.iso_utc(:'t1'::timestamptz),
          'in the payloads'' fixed-width UTC form, so it compares as text');
select is((select imei from trips.trips where vehicle_id = :'v1'), :'d1',
          'the trip carries the device that was linked when it started');
select is((select operating_day from trips.trips where vehicle_id = :'v1'), core.operating_day(:'t1'::timestamptz),
          'and the operating day it belongs to');

select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, now(), 20, 1, %L)', :'v1', '{}',
                              format('[{"started_at": "%s", "status": "live", "route_key": "githurai-kencom"},
                                       {"started_at": "%s", "status": "live", "route_key": "x-y"}]',
                                     :'t1'::timestamptz, :'t2'::timestamptz)),
                       'RD409', 'live_trip_conflict', 'a batch carrying two live trips is refused');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, %L, 1, 1, %L)', :'v1', '{}',
                              :'t1'::timestamptz - interval '1 day', '[]'),
                       'RD409', 'cursor_backwards', 'the cursor may not retreat');

select is((select trips_written from trips.engine_apply(:'v1', '{"phase": "idle"}', :'t2'::timestamptz, 40, 1,
                   format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived", "route_key": "githurai-kencom", "distance_m": 18400, "duration_s": 5400, "taken": 0},
                            {"started_at": "%s", "status": "live", "route_key": "kencom-githurai"}]',
                          :'t1'::timestamptz, :'t1'::timestamptz + interval '90 minutes', :'t2'::timestamptz)::jsonb,
                   format('[{"type": "trips.trip_closed", "at": "%s", "payload": {"started_at": "%s", "reason": "arrived"}}]',
                          :'t2'::timestamptz, :'t1'::timestamptz)::jsonb)),
          2, 'the batch closes one trip and opens the next');
select is((select count(*) from trips.trips where vehicle_id = :'v1'), 2::bigint, 'and the closed trip was updated, not duplicated');
select is((select count(*) from trips.trips where vehicle_id = :'v1' and status = 'live'), 1::bigint, 'one live trip remains');
select is((select count(*) from core.events where type = 'trips.trip_closed'), 1::bigint, 'the engine event is on the outbox');
select is((select (payload ->> 'trip_id')::uuid from core.events where type = 'trips.trip_closed'),
          (select id from trips.trips where vehicle_id = :'v1' and status = 'done'),
          'and it carries the id of the trip it closed');
select is((select close_reason from trips.trips where vehicle_id = :'v1' and status = 'done'), 'arrived',
          'the trip keeps why it ended');
select is((select close_reason from trips.trips where vehicle_id = :'v1' and status = 'live'), null,
          'a live trip has no reason yet');
select is((select close_reason from trips.trip_get(:'owner_a', :'a', (select id from trips.trips where vehicle_id = :'v1' and status = 'done'))),
          'arrived', 'and the reason is on the trip the owner reads');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, %L, 41, 1, %L, %L)', :'v1', '{}', :'t2'::timestamptz, '[]',
                              format('[{"type": "trips.trip_closed", "at": "%s", "payload": {"started_at": "%s"}}]',
                                     :'t2'::timestamptz, :'t2'::timestamptz - interval '7 hours')),
                       'RD400', 'events_invalid', 'a trip_closed naming no closed trip of the vehicle refuses the batch');
select tap.throws_hint(format('select * from trips.engine_apply(%L, %L, %L, 41, 1, %L, %L)', :'v1', '{}', :'t2'::timestamptz, '[]',
                              format('[{"type": "trips.trip_closed", "at": "%s", "payload": {"started_at": "%s"}}]',
                                     :'t2'::timestamptz, :'t2'::timestamptz)),
                       'RD400', 'events_invalid', 'and so does one naming the trip that is still live');

select is((select count(*) from trips.list_for_day(:'owner_a', :'a', core.operating_day(:'t1'::timestamptz))), 2::bigint,
          'the owner sees the day');
select is((select count(*) from trips.list_for_day(:'member_a', :'a', core.operating_day(:'t1'::timestamptz), :'v2')), 0::bigint,
          'a scoped member sees nothing for a vehicle outside their scope');
select is((select count(*) from trips.live_for_tenant(:'owner_a', :'a')), 1::bigint, 'the live tile shows one trip');
select is((select status from trips.trip_get(:'owner_a', :'a', (select id from trips.trips where status = 'done'))), 'done',
          'a single trip reads back');
select tap.throws_hint(format('select trips.trip_get(%L, %L, %L)', :'owner_a', :'a', gen_random_uuid()),
                       'RD404', 'trip_not_found', 'an unknown trip id is not found');

select is(trips.hour_band('2026-10-17 03:30:00+03'::timestamptz), 0::smallint, 'the operating day starts in band 0');
select is(trips.hour_band('2026-10-17 02:00:00+03'::timestamptz), 7::smallint, 'and the small hours are band 7');

insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, taken_cents, operating_day,
                        close_reason)
select :'a', :'v2', 'done', :'t1'::timestamptz - (g * interval '1 day'),
       :'t1'::timestamptz - (g * interval '1 day') + interval '1 hour', 'ngong-town', 20000 + g * 1000,
       core.operating_day(:'t1'::timestamptz - (g * interval '1 day')), 'arrived'
from generate_series(1, 5) g;
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, taken_cents, operating_day,
                        close_reason)
select :'a', :'v2', 'done', :'t1'::timestamptz - (g * interval '1 day') + (r.n * interval '2 hours'),
       :'t1'::timestamptz - (g * interval '1 day') + (r.n * interval '2 hours') + interval '30 minutes', 'ngong-town', 900000,
       core.operating_day(:'t1'::timestamptz - (g * interval '1 day')), r.reason
from generate_series(1, 3) g, (values (1, 'long_stop'), (2, 'gap')) r(n, reason);
select is((select row(cells, stamped)::text from trips.job_refresh_expected_takings(28, 5, 1)), '(1,1)',
          'a route with five measured trips publishes one cell, and stamps at most the limit of trips with it');
select is((select median_cents from trips.expected_for_route(:'owner_a', :'a', 'ngong-town', :'t1'::timestamptz)), 23000,
          'and the median is what a trip on it usually takes, untouched by long-stop and gap trips');
select is((select cells from trips.job_refresh_expected_takings(28, 5)), 1, 'the next call publishes the same cell');
select is((select row(cells, stamped)::text from trips.job_refresh_expected_takings(28, 5)), '(1,0)',
          'and once every trip carries its cell''s median a call stamps nothing, so the repeats end');
select is((select count(*) from trips.trips where vehicle_id = :'v2' and close_reason = 'arrived' and expected_cents = 23000),
          5::bigint, 'each paid run on the route carries the median');
select tap.throws_hint('select * from trips.job_refresh_expected_takings(28, 5, 0)', 'RD400', 'limit_invalid',
                       'a limit under 1 is refused');
select is((select cells from trips.job_refresh_expected_takings(28, 6)), 0, 'a route below the minimum sample publishes nothing');

update trips.trips set started_at = date_trunc('second', now()) - interval '2 days', ended_at = null, status = 'live',
                       close_reason = null, route_key = 'ngong-live', start_zone = 'Ngong'
where vehicle_id = :'v2' and started_at = (select min(started_at) from trips.trips where vehicle_id = :'v2');
select is(trips.job_close_stale_trips(interval '6 hours'), 1, 'a trip abandoned by a dead tracker is closed');
select is((select stale_close from trips.trips where vehicle_id = :'v2' and close_reason = 'stale'), true,
          'and marked as a stale close, so no report counts it as measured');
select is((select route_key from trips.trips where vehicle_id = :'v2' and close_reason = 'stale'), 'ngong-stale',
          'a closed trip no longer carries the live route key');
select is((select payload ->> 'trip_id' from core.events where type = 'trips.trip_closed' and payload ->> 'reason' = 'stale'),
          (select id::text from trips.trips where vehicle_id = :'v2' and close_reason = 'stale'),
          'the stale close names its trip');
select is((select array(select k from jsonb_object_keys(payload) k order by k collate "C") from core.events
           where type = 'trips.trip_closed' and payload ->> 'reason' = 'stale'),
          array['at', 'distance_m', 'end', 'end_zone', 'ended_at', 'reason', 'route_key', 'start_zone', 'started_at',
                'status', 'tenant_id', 'trip_id', 'vehicle_id'],
          'in the same payload shape the engine uses');
select is((select payload ->> 'started_at' from core.events where type = 'trips.trip_closed' and payload ->> 'reason' = 'stale'),
          trips.iso_utc(date_trunc('second', now()) - interval '2 days'), 'with times in the engine''s fixed-width UTC form');

select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 003A', null)).id as v3 \gset
select date_trunc('second', now()) - interval '10 hours' as s1 \gset
create function pg_temp.apply(p_vehicle uuid, p_seq bigint, p_cursor timestamptz, p_trips jsonb,
                              p_events jsonb default '[]'::jsonb)
returns text language sql as $$
    select trips_written || '/' || events_written
    from trips.engine_apply(p_vehicle, '{}'::jsonb, p_cursor, p_seq, 1, p_trips, p_events)
$$;
create function pg_temp.trip(p_started timestamptz, p_status text, p_route text, p_ended timestamptz default null,
                             p_reason text default null, p_duration integer default null)
returns jsonb language sql as $$
    select jsonb_strip_nulls(jsonb_build_object('started_at', p_started, 'status', p_status, 'route_key', p_route,
                                                'ended_at', p_ended, 'reason', p_reason, 'duration_s', p_duration))
$$;
create function pg_temp.closed(p_started timestamptz, p_reason text)
returns jsonb language sql as $$
    select jsonb_build_array(jsonb_build_object('type', 'trips.trip_closed', 'at', p_started,
                                                'payload', jsonb_build_object('started_at', p_started, 'reason', p_reason)))
$$;
create function pg_temp.trip_id(p_vehicle uuid, p_started timestamptz)
returns text language sql as $$
    select id::text from trips.trips where vehicle_id = p_vehicle and started_at = p_started
$$;

select is(pg_temp.apply(:'v3', 1, :'s1'::timestamptz + interval '5 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1', 'live', 'alpha-live', p_duration => 300))),
          '1/0', 'the engine opens a trip');
select is(pg_temp.apply(:'v3', 2, :'s1'::timestamptz + interval '20 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '15 minutes', 'live', 'beta-live'))),
          '1/1', 'a batch that no longer names the stored live trip closes it as stale and carries on');
select is((select close_reason || '/' || stale_close || '/' || route_key from trips.trips
           where vehicle_id = :'v3' and started_at = :'s1'),
          'stale/true/alpha-stale', 'so an engine that started from scratch recovers, and the lost trip is not counted as measured');
select is((select ended_at from trips.trips where vehicle_id = :'v3' and started_at = :'s1'),
          :'s1'::timestamptz + interval '5 minutes', 'it ends at the last thing known about it');
select is((select count(*) from core.events where type = 'trips.trip_closed'
           and payload ->> 'trip_id' = pg_temp.trip_id(:'v3', :'s1')
           and payload ->> 'reason' = 'stale' and payload -> 'end' = 'null'::jsonb),
          1::bigint, 'and is announced once, in the stale shape, with no end point');
select is((select count(*) from trips.trips where vehicle_id = :'v3' and status = 'live'), 1::bigint,
          'the new live trip is the only one');

select is(pg_temp.apply(:'v3', 3, :'s1'::timestamptz + interval '40 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '15 minutes', 'done', 'beta-gamma',
                                                       :'s1'::timestamptz + interval '35 minutes', 'arrived')),
                        pg_temp.closed(:'s1'::timestamptz + interval '15 minutes', 'arrived')),
          '1/1', 'the engine closes its trip');
select is(pg_temp.apply(:'v3', 3, :'s1'::timestamptz + interval '40 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '15 minutes', 'done', 'beta-gamma',
                                                       :'s1'::timestamptz + interval '35 minutes', 'arrived')),
                        pg_temp.closed(:'s1'::timestamptz + interval '15 minutes', 'arrived')),
          '0/0', 'the same batch again is a repeat and changes nothing');
select tap.throws_hint(format('select pg_temp.apply(%L, 2, %L, %L)', :'v3', :'s1'::timestamptz + interval '40 minutes', '[]'),
                       'RD409', 'cursor_backwards', 'a lower sequence at the same cursor time is backwards too');
select is(pg_temp.apply(:'v3', 4, :'s1'::timestamptz + interval '45 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '15 minutes', 'done', 'beta-gamma',
                                                       :'s1'::timestamptz + interval '35 minutes', 'arrived')),
                        pg_temp.closed(:'s1'::timestamptz + interval '15 minutes', 'arrived')),
          '1/0', 'a close already announced is written again but not announced again');
select is((select count(*) from core.events where type = 'trips.trip_closed'
           and payload ->> 'trip_id' = pg_temp.trip_id(:'v3', :'s1'::timestamptz + interval '15 minutes')),
          1::bigint, 'so a retried or overlapping batch puts the close on the outbox once');

select is(pg_temp.apply(:'v3', 5, :'s1'::timestamptz + interval '50 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '45 minutes', 'live', 'gamma-live',
                                                       p_duration => 60))),
          '1/0', 'the next trip opens');
select is(trips.job_close_stale_trips(interval '6 hours'), 1, 'the stale job closes it when the tracker falls silent');
select is(pg_temp.apply(:'v3', 6, :'s1'::timestamptz + interval '70 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '45 minutes', 'live', 'gamma-live',
                                                       p_duration => 1500))),
          '1/0', 'late records resume a trip only the stale job closed');
select is((select status || '/' || stale_close from trips.trips
           where vehicle_id = :'v3' and started_at = :'s1'::timestamptz + interval '45 minutes'),
          'live/false', 'it is live again and no longer a stale close');
select is(pg_temp.apply(:'v3', 7, :'s1'::timestamptz + interval '80 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '45 minutes', 'done', 'gamma-delta',
                                                       :'s1'::timestamptz + interval '75 minutes', 'arrived')),
                        pg_temp.closed(:'s1'::timestamptz + interval '45 minutes', 'arrived')),
          '1/1', 'the engine closes it from what was measured');
select is((select array_agg(payload ->> 'reason' order by id) from core.events where type = 'trips.trip_closed'
           and payload ->> 'trip_id' = pg_temp.trip_id(:'v3', :'s1'::timestamptz + interval '45 minutes')),
          array['stale', 'arrived'], 'and that close follows the stale one as a correction for the same trip');
select is(pg_temp.apply(:'v3', 8, :'s1'::timestamptz + interval '90 minutes',
                        jsonb_build_array(pg_temp.trip(:'s1'::timestamptz + interval '45 minutes', 'live', 'gamma-live'))),
          '0/0', 'a trip the engine closed is never reopened by a live one');
select is((select status || '/' || close_reason from trips.trips
           where vehicle_id = :'v3' and started_at = :'s1'::timestamptz + interval '45 minutes'),
          'done/arrived', 'it stays as the engine closed it');

select * from finish();
