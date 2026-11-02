-- Engine version 2's trip details and events: the writers store them through one helper, an absent key clears its
-- column, a trip's events are replaced whole on every write, and a malformed detail is refused as trips_invalid
-- before the table's checks would name a constraint.
select plan(26);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611350') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDE 551A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDE 551A', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id = :'v1';
select set_config('tap.v1', :'v1', false);

create function pg_temp.at(p interval) returns timestamptz language sql stable as $$
    select date_trunc('hour', now()) - interval '5 hours' + p
$$;
create function pg_temp.ev(p_type text, p_at interval, p_zone text default null) returns jsonb language sql stable as $$
    select jsonb_build_object('type', p_type, 'at', pg_temp.at(p_at), 'zone', p_zone)
$$;
create function pg_temp.trip(p_extra jsonb) returns jsonb language sql stable as $$
    select jsonb_build_object('started_at', pg_temp.at('0'), 'ended_at', pg_temp.at('1 hour'), 'status', 'done',
                              'reason', 'arrived', 'route_key', 'a-b') || p_extra
$$;
create function pg_temp.refused(p_extra jsonb) returns text language sql stable as $$
    select format('select trips_written from trips.engine_apply(%L, %L, %L, 1, 2, %L)', current_setting('tap.v1'),
                  '{}', pg_temp.at('5 hours'), jsonb_build_array(pg_temp.trip(p_extra)))
$$;

select pg_temp.trip(jsonb_build_object(
    'threshold_version', 1, 'departure_odometer_m', 120000, 'arrival_odometer_m', 129500, 'km_source', 'gps',
    'checkpoints_passed', 3, 'checkpoints_total', 4,
    'events', jsonb_build_array(pg_temp.ev('departed', '0', 'Alpha'), pg_temp.ev('checkpoint', '30 minutes', 'Mid'),
                                pg_temp.ev('arrived', '1 hour', 'Bravo')))) as tf \gset
select jsonb_build_object('started_at', pg_temp.at('2 hours'), 'status', 'live', 'route_key', 'b-a',
                          'departure_odometer_m', 130000,
                          'events', jsonb_build_array(pg_temp.ev('departed', '2 hours', 'Bravo'))) as tl \gset

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours'), 1, 2,
                                                         jsonb_build_array(:'tf'::jsonb, :'tl'::jsonb))),
          2, 'engine_apply writes version 2 trips with their details');
select is((select row(threshold_version, departure_odometer_m, arrival_odometer_m, km_source, checkpoints_passed,
                      checkpoints_total)::text
           from trips.trips where vehicle_id = :'v1' and started_at = pg_temp.at('0')),
          row(1, 120000, 129500, 'gps', 3, 4)::text, 'the details land on their columns');
select is((select row(r.reasons, r.threshold_version, r.departure_odometer_m, r.arrival_odometer_m, r.km_source,
                      r.checkpoints_passed, r.checkpoints_total)::text
           from trips.trip_get(:'owner_a', :'a', (select id from trips.trips
                                                  where vehicle_id = :'v1' and started_at = pg_temp.at('0'))) r),
          row('{}'::text[], 1, 120000, 129500, 'gps', 3, 4)::text, 'the trip reads return them');
select is((select array_agg(row(e.seq, e.type, e.at, e.zone)::text order by e.seq)
           from trips.trip_events e join trips.trips t on t.id = e.trip_id
           where t.vehicle_id = :'v1' and t.started_at = pg_temp.at('0') and e.tenant_id = :'a'),
          array[row(1, 'departed', pg_temp.at('0'), 'Alpha')::text,
                row(2, 'checkpoint', pg_temp.at('30 minutes'), 'Mid')::text,
                row(3, 'arrived', pg_temp.at('1 hour'), 'Bravo')::text],
          'its events are kept in order, under the trip''s tenant');
select is((select row(t.departure_odometer_m, t.arrival_odometer_m,
                      (select count(*) from trips.trip_events e where e.trip_id = t.id))::text
           from trips.trips t where t.vehicle_id = :'v1' and t.status = 'live'),
          row(130000, null::bigint, 1)::text, 'a live trip keeps what it knows so far');

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours 30 minutes'), 1, 2,
                   jsonb_build_array(:'tf'::jsonb || jsonb_build_object('events',
                                         jsonb_build_array(pg_temp.ev('departed', '0'), pg_temp.ev('closed', '1 hour'))),
                                     :'tl'::jsonb))),
          2, 'the trips are sent again');
select is((select array_agg(e.type order by e.seq) from trips.trip_events e join trips.trips t on t.id = e.trip_id
           where t.vehicle_id = :'v1' and t.started_at = pg_temp.at('0')),
          array['departed', 'closed'], 'a re-sent trip''s events replace its old ones, never doubling them');
select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours 45 minutes'), 1, 2,
                                             jsonb_build_array(pg_temp.trip('{}'), :'tl'::jsonb));
select is((select row(threshold_version, departure_odometer_m, arrival_odometer_m, km_source, checkpoints_passed,
                      checkpoints_total, (select count(*) from trips.trip_events e where e.trip_id = t.id))::text
           from trips.trips t where t.vehicle_id = :'v1' and t.started_at = pg_temp.at('0')),
          row(null::integer, null::bigint, null::bigint, null::text, null::smallint, null::smallint, 0)::text,
          'a trip sent without its details loses them');

select tap.throws_hint(pg_temp.refused('{"departure_odometer_m": "120000"}'), 'RD400', 'trips_invalid',
                       'an odometer is a number');
select tap.throws_hint(pg_temp.refused('{"arrival_odometer_m": 4294967296}'), 'RD400', 'trips_invalid',
                       'an odometer fits a uint32');
select tap.throws_hint(pg_temp.refused('{"departure_odometer_m": -1}'), 'RD400', 'trips_invalid',
                       'an odometer is never negative');
select tap.throws_hint(pg_temp.refused('{"km_source": "obd"}'), 'RD400', 'trips_invalid', 'km come from can or gps');
select tap.throws_hint(pg_temp.refused('{"checkpoints_passed": 2}'), 'RD400', 'trips_invalid',
                       'a checkpoint count has both halves');
select tap.throws_hint(pg_temp.refused('{"checkpoints_passed": 5, "checkpoints_total": 4}'), 'RD400', 'trips_invalid',
                       'a trip never passes more checkpoints than it has');
select tap.throws_hint(pg_temp.refused('{"checkpoints_passed": 1.5, "checkpoints_total": 4}'), 'RD400',
                       'trips_invalid', 'checkpoints are counted whole');
select tap.throws_hint(pg_temp.refused('{"threshold_version": 99}'), 'RD400', 'trips_invalid',
                       'a threshold version names a stored one');
select tap.throws_hint(pg_temp.refused('{"events": {}}'), 'RD400', 'trips_invalid', 'events is an array');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('events',
                           (select jsonb_agg(pg_temp.ev('checkpoint', '10 minutes')) from generate_series(1, 101)))),
                       'RD400', 'trips_invalid', 'a trip has at most 100 events');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('events', jsonb_build_array(pg_temp.ev('paused', '10 minutes')))),
                       'RD400', 'trips_invalid', 'an event has a known type');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('events', jsonb_build_array(pg_temp.ev('arrived', '2 hours')))),
                       'RD400', 'trips_invalid', 'an event lies inside its trip');
select tap.throws_hint(pg_temp.refused('{"events": [{"type": "departed"}]}'), 'RD400', 'trips_invalid',
                       'an event has a time');
select tap.throws_hint(pg_temp.refused('{"events": [{"type": "departed", "at": "soon"}]}'), 'RD400', 'trips_invalid',
                       'an event''s time is a timestamp');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('events',
                           jsonb_build_array(pg_temp.ev('departed', '0') || '{"zone": 7}'))),
                       'RD400', 'trips_invalid', 'an event''s zone is a name');

select throws_ok(format($$update trips.trips set checkpoints_passed = 1 where vehicle_id = %L and status = 'done'$$,
                        :'v1'),
                 '23514', null, 'the table refuses half a checkpoint count');
select throws_ok(format($$update trips.trips set arrival_odometer_m = -1 where vehicle_id = %L and status = 'done'$$,
                        :'v1'),
                 '23514', null, 'the table refuses a negative odometer');

select id as live_id from trips.trips where vehicle_id = :'v1' and status = 'live' \gset
delete from trips.trips where id = :'live_id';
select is((select count(*) from trips.trip_events where trip_id = :'live_id'), 0::bigint,
          'a deleted trip takes its events with it');

select * from finish();
