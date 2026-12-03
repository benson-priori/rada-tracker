-- A trip whose engine state holds an arrival waiting on its stay (0078) entered a terminus and fell silent there:
-- the stale job closes it as that arrival, through engine_apply, at the entry, never as stale; a pending close it
-- cannot apply falls back to the stale close.
select plan(16);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 101A', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 102A', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDA 103A', null)).id as v3 \gset
select date_trunc('second', now()) - interval '10 hours' as s1 \gset

create function pg_temp.live(p_started timestamptz)
returns jsonb language sql as $$
    select jsonb_build_object('started_at', p_started, 'status', 'live', 'route_key', 'alpha-stage--live',
                              'start_zone', 'Alpha Stage', 'distance_m', 9400, 'duration_s', 540)
$$;
create function pg_temp.arrival(p_started timestamptz, p_status text default 'done')
returns jsonb language sql as $$
    select jsonb_build_object(
        'trip', jsonb_build_object('started_at', p_started, 'ended_at', p_started + interval '8 minutes',
                                   'status', p_status, 'reason', 'arrived', 'reasons', '[]'::jsonb,
                                   'start_zone', 'Alpha Stage', 'end_zone', 'Bravo Terminus',
                                   'via', jsonb_build_array('Alpha Stage', 'Bravo Terminus'), 'distance_m', 9000,
                                   'duration_s', 480, 'max_speed', 40, 'stops', 0,
                                   'route_key', 'alpha-stage--bravo-terminus', 'zone_set_version', 1,
                                   'events', jsonb_build_array(
                                       jsonb_build_object('type', 'departed', 'at', p_started, 'zone', 'Alpha Stage'),
                                       jsonb_build_object('type', 'arrived', 'at', p_started + interval '8 minutes',
                                                          'zone', 'Bravo Terminus'))),
        'event', jsonb_build_object('type', 'trips.trip_closed', 'at', p_started + interval '8 minutes',
                                    'payload', jsonb_build_object('started_at', p_started, 'reason', 'arrived',
                                                                  'status', p_status, 'end_zone', 'Bravo Terminus')))
$$;
create function pg_temp.pending(p_closed jsonb)
returns jsonb language sql as $$
    select jsonb_build_object('schema', 4, 'state', 'en_route',
                              'pending', jsonb_build_object('zone', jsonb_build_object('name', 'Bravo Terminus'),
                                                            'closed', p_closed, 'excursion', null, 'stay', '[]'::jsonb))
$$;
create function pg_temp.open(p_vehicle uuid, p_state jsonb, p_started timestamptz)
returns text language sql as $$
    select trips_written || '/' || events_written
    from trips.engine_apply(p_vehicle, p_state, p_started + interval '9 minutes', 7, 2,
                            jsonb_build_array(pg_temp.live(p_started)))
$$;

select is(pg_temp.open(:'v1', pg_temp.pending(pg_temp.arrival(:'s1')), :'s1'), '1/0',
          'the engine writes the trip live while its arrival waits on a stay');
select is(pg_temp.open(:'v2', pg_temp.pending(pg_temp.arrival(:'s1', 'cruising')), :'s1'), '1/0',
          'a second vehicle''s pending close is one engine_apply would refuse');
select is(pg_temp.open(:'v3', pg_temp.pending(pg_temp.arrival(:'s1'::timestamptz - interval '1 hour')), :'s1'), '1/0',
          'a third''s pending close names another trip');

select is(trips.job_close_stale_trips(interval '6 hours'), 3, 'the stale job closes all three silent trips');
select is((select row(status, close_reason, stale_close, end_zone, distance_m, ended_at)::text from trips.trips
           where vehicle_id = :'v1'),
          row('done', 'arrived', false, 'Bravo Terminus', 9000, :'s1'::timestamptz + interval '8 minutes')::text,
          'a trip silent in the terminus it entered arrived there, at the entry, with the figures it had then');
select is((select array_agg(e.type order by e.at) from trips.trip_events e
           join trips.trips t on t.id = e.trip_id where t.vehicle_id = :'v1'),
          array['departed', 'arrived'], 'and its timeline is the engine''s');
select is((select array_agg(payload ->> 'reason') from core.events
           where type = 'trips.trip_closed' and payload ->> 'vehicle_id' = :'v1'),
          array['arrived'], 'its close is announced once, as the arrival');
select is((select payload ->> 'trip_id' from core.events
           where type = 'trips.trip_closed' and payload ->> 'vehicle_id' = :'v1'),
          (select id::text from trips.trips where vehicle_id = :'v1'), 'naming its trip');
select is((select row(state -> 'pending' -> 'closed' = pg_temp.arrival(:'s1'), cursor_seq)::text
           from trips.engine_states where vehicle_id = :'v1'),
          row(true, 7)::text, 'the engine state and cursor stay as the engine left them');
select is((select row(status, close_reason, stale_close)::text from trips.trips where vehicle_id = :'v2'),
          row('short', 'stale', true)::text, 'a pending close engine_apply refuses falls back to the stale close');
select is((select row(status, close_reason, stale_close)::text from trips.trips where vehicle_id = :'v3'),
          row('short', 'stale', true)::text, 'and so does one that names another trip');
select is((select count(*) from core.events where type = 'trips.trip_closed'
           and payload ->> 'vehicle_id' in (:'v2', :'v3') and payload ->> 'reason' = 'stale'),
          2::bigint, 'each announced once as stale');

select is(trips.job_close_stale_trips(interval '6 hours'), 0, 'a second run finds nothing left open');

select is((select trips_written || '/' || events_written
           from trips.engine_apply(:'v1', '{"schema": 2, "state": "at_terminus"}'::jsonb,
                                   :'s1'::timestamptz + interval '5 hours', 8, 2,
                                   jsonb_build_array(pg_temp.arrival(:'s1') -> 'trip'),
                                   jsonb_build_array(pg_temp.arrival(:'s1') -> 'event'))),
          '1/0', 'when the tracker wakes and the engine confirms the same arrival, nothing is announced twice');
select is((select row(status, close_reason, stale_close, ended_at)::text from trips.trips where vehicle_id = :'v1'),
          row('done', 'arrived', false, :'s1'::timestamptz + interval '8 minutes')::text,
          'and the trip is as the stale job wrote it');
select is((select count(*) from trips.trip_events e join trips.trips t on t.id = e.trip_id where t.vehicle_id = :'v1'),
          2::bigint, 'with its timeline not doubled');

select * from finish();
