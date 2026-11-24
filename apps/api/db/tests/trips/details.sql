-- Engine version 2's trip details, events and checkpoints: the writers store them through one helper, an absent key
-- clears its column, a trip's events and checkpoints are replaced whole on every write, and a malformed detail is
-- refused as trips_invalid before the table's checks would name a constraint.
select plan(55);

select tap.mk_tenant('A') as a \gset
select tap.mk_tenant('B') as b \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611350') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDE 551A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDE 551A', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
select tap.luhn_imei('35400239611368') as d2 \gset
select tap.mk_device(:'d2', :'a', 'assigned', 'KDE 552A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDE 552A', null)).id as v2 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v2', :'d2');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id in (:'v1', :'v2');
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
create function pg_temp.cp(p_lat double precision, p_lon double precision, p_at interval, p_counted boolean)
returns jsonb language sql stable as $$
    select jsonb_build_object('lat', p_lat, 'lon', p_lon, 'passed_at', pg_temp.at(p_at), 'counted', p_counted)
$$;
create function pg_temp.cps(p_passed integer, variadic p_cps jsonb[]) returns jsonb language sql stable as $$
    select jsonb_build_object('checkpoints_passed', p_passed, 'checkpoints_total', cardinality(p_cps),
                              'checkpoints', to_jsonb(p_cps))
$$;
create function pg_temp.cp_rows(p_vehicle uuid, p_started interval) returns text[] language sql stable as $$
    select array_agg(row(c.idx, c.lat, c.lon, c.passed_at, c.counted)::text order by c.idx)
    from trips.trip_checkpoints c join trips.trips t on t.id = c.trip_id and t.tenant_id = c.tenant_id
    where t.vehicle_id = p_vehicle and t.started_at = pg_temp.at(p_started)
$$;

select pg_temp.trip(jsonb_build_object(
    'threshold_version', 1, 'departure_odometer_m', 120000, 'arrival_odometer_m', 129500, 'km_source', 'gps',
    'events', jsonb_build_array(pg_temp.ev('departed', '0', 'Alpha'), pg_temp.ev('checkpoint', '30 minutes', 'Mid'),
                                pg_temp.ev('arrived', '1 hour', 'Bravo')))
    || pg_temp.cps(3, pg_temp.cp(-1.28, 36.81, '10 minutes', true), pg_temp.cp(-1.29, 36.82, '20 minutes', true),
                   pg_temp.cp(-1.3, 36.83, null, false), pg_temp.cp(-1.31, 36.84, '40 minutes', true))) as tf \gset
select pg_temp.trip(pg_temp.cps(2, pg_temp.cp(-1.4, 36.9, '15 minutes', true),
                                pg_temp.cp(-1.41, 36.91, '45 minutes', true))) as t2 \gset
select trips_written from trips.engine_apply(:'v2', '{}', pg_temp.at('3 hours'), 1, 2, jsonb_build_array(:'t2'::jsonb));
select id as t2_id from trips.trips where vehicle_id = :'v2' \gset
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
select is(pg_temp.cp_rows(:'v1', '0'),
          array[row(1, -1.28::double precision, 36.81::double precision, pg_temp.at('10 minutes'), true)::text,
                row(2, -1.29::double precision, 36.82::double precision, pg_temp.at('20 minutes'), true)::text,
                row(3, -1.3::double precision, 36.83::double precision, null::timestamptz, false)::text,
                row(4, -1.31::double precision, 36.84::double precision, pg_temp.at('40 minutes'), true)::text],
          'its checkpoints are kept in route order, under the trip''s tenant');
select is((select row(t.departure_odometer_m, t.arrival_odometer_m,
                      (select count(*) from trips.trip_events e where e.trip_id = t.id))::text
           from trips.trips t where t.vehicle_id = :'v1' and t.status = 'live'),
          row(130000, null::bigint, 1)::text, 'a live trip keeps what it knows so far');

select is((select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours 30 minutes'), 1, 2,
                   jsonb_build_array(:'tf'::jsonb || jsonb_build_object('events',
                                         jsonb_build_array(pg_temp.ev('departed', '0'), pg_temp.ev('closed', '1 hour')))
                                     || pg_temp.cps(1, pg_temp.cp(-1.28, 36.81, '10 minutes', true),
                                                    pg_temp.cp(-1.31, 36.84, null, false)),
                                     :'tl'::jsonb))),
          2, 'the trips are sent again');
select is((select array_agg(e.type order by e.seq) from trips.trip_events e join trips.trips t on t.id = e.trip_id
           where t.vehicle_id = :'v1' and t.started_at = pg_temp.at('0')),
          array['departed', 'closed'], 'a re-sent trip''s events replace its old ones, never doubling them');
select is(pg_temp.cp_rows(:'v1', '0'),
          array[row(1, -1.28::double precision, 36.81::double precision, pg_temp.at('10 minutes'), true)::text,
                row(2, -1.31::double precision, 36.84::double precision, null::timestamptz, false)::text],
          'a re-sent trip''s checkpoints replace its old ones whole');
select trips_written from trips.engine_apply(:'v1', '{}', pg_temp.at('3 hours 45 minutes'), 1, 2,
                                             jsonb_build_array(pg_temp.trip('{}'), :'tl'::jsonb));
select is((select row(threshold_version, departure_odometer_m, arrival_odometer_m, km_source, checkpoints_passed,
                      checkpoints_total, (select count(*) from trips.trip_events e where e.trip_id = t.id),
                      (select count(*) from trips.trip_checkpoints c where c.trip_id = t.id))::text
           from trips.trips t where t.vehicle_id = :'v1' and t.started_at = pg_temp.at('0')),
          row(null::integer, null::bigint, null::bigint, null::text, null::smallint, null::smallint, 0, 0)::text,
          'a trip sent without its details loses them');
select is(pg_temp.cp_rows(:'v2', '0'),
          array[row(1, -1.4::double precision, 36.9::double precision, pg_temp.at('15 minutes'), true)::text,
                row(2, -1.41::double precision, 36.91::double precision, pg_temp.at('45 minutes'), true)::text],
          'another trip''s checkpoints are never touched');
select trips_written from trips.engine_apply(:'v2', '{}', pg_temp.at('4 hours'), 1, 2,
                   jsonb_build_array(pg_temp.trip('{"checkpoints_passed": 2, "checkpoints_total": 2,
                                                   "checkpoints": null}')));
select is((select count(*) from trips.trip_checkpoints where trip_id = :'t2_id'), 0::bigint,
          'a null key clears the checkpoints, and counts may come without them');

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
select tap.throws_hint(pg_temp.refused(jsonb_build_object('started_at', pg_temp.at('2 hours'), 'status', 'live',
                                                          'ended_at', null, 'reason', null,
                                                          'events', '[{"type": "departed", "at": "infinity"}]'::jsonb)),
                       'RD400', 'trips_invalid', 'an event is never at infinity, even on a live trip');
select tap.throws_hint(pg_temp.refused('{"events": [{"type": "departed"}]}'), 'RD400', 'trips_invalid',
                       'an event has a time');
select tap.throws_hint(pg_temp.refused('{"events": [{"type": "departed", "at": "soon"}]}'), 'RD400', 'trips_invalid',
                       'an event''s time is a timestamp');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('events',
                           jsonb_build_array(pg_temp.ev('departed', '0') || '{"zone": 7}'))),
                       'RD400', 'trips_invalid', 'an event''s zone is a name');

select pg_temp.cp(-1.28, 36.81, '10 minutes', true) as cp_in, pg_temp.cp(-1.29, 36.82, null, false) as cp_out \gset
select tap.throws_hint(pg_temp.refused('{"checkpoints": {}}'), 'RD400', 'trips_invalid', 'checkpoints is an array');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in')), 'RD400', 'trips_invalid',
                       'a route has at least 2 checkpoints');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('checkpoints_passed', 0, 'checkpoints_total', 9,
                           'checkpoints', (select jsonb_agg(:'cp_out'::jsonb) from generate_series(1, 9)))),
                       'RD400', 'trips_invalid', 'a route has at most 8 checkpoints');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(0, '1', :'cp_out')), 'RD400', 'trips_invalid',
                       'a checkpoint is an object');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || jsonb_build_object('tenant_id', :'b'),
                                                   :'cp_out')),
                       'RD400', 'trips_invalid', 'a checkpoint names no key but its own, not even a tenant');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(0, :'cp_out'::jsonb - 'passed_at', :'cp_out')), 'RD400',
                       'trips_invalid', 'a checkpoint has all four keys');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(0, :'cp_out'::jsonb || '{"counted": "yes"}', :'cp_out')), 'RD400',
                       'trips_invalid', 'counted is a boolean, never a word a cast would read as true');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"lat": "-1.28"}', :'cp_out')), 'RD400',
                       'trips_invalid', 'a latitude is a number, not a string');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"lat": "NaN"}', :'cp_out')), 'RD400',
                       'trips_invalid', 'a latitude is never NaN');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"lat": "1e400"}', :'cp_out')), 'RD400',
                       'trips_invalid', 'a latitude is never a string, even one of digits');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"lon": 1e400}', :'cp_out')), 'RD400',
                       'trips_invalid', 'a longitude fits a double');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"lat": 90.5}', :'cp_out')), 'RD400',
                       'trips_invalid', 'a latitude lies on the map');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"lon": -180.5}', :'cp_out')), 'RD400',
                       'trips_invalid', 'a longitude lies on the map');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, pg_temp.cp(-1.28, 36.81, '2 hours', true), :'cp_out')),
                       'RD400', 'trips_invalid', 'a checkpoint is passed inside its trip');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"passed_at": "soon"}', :'cp_out')),
                       'RD400', 'trips_invalid', 'a checkpoint''s passed_at is a time');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in'::jsonb || '{"passed_at": "infinity"}', :'cp_out')
                                       || jsonb_build_object('started_at', pg_temp.at('2 hours'), 'status', 'live',
                                                             'ended_at', null, 'reason', null)),
                       'RD400', 'trips_invalid', 'a checkpoint is never passed at infinity, even on a live trip');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, pg_temp.cp(-1.28, 36.81, null, true), :'cp_out')), 'RD400',
                       'trips_invalid', 'a checkpoint counts only once passed');
select tap.throws_hint(pg_temp.refused(jsonb_build_object('checkpoints', jsonb_build_array(:'cp_out'::jsonb,
                                                                                            :'cp_out'::jsonb))),
                       'RD400', 'trips_invalid', 'checkpoints come with their counts');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(1, :'cp_in', :'cp_out') || '{"checkpoints_total": 3}'), 'RD400',
                       'trips_invalid', 'checkpoints_total is the number of checkpoints');
select tap.throws_hint(pg_temp.refused(pg_temp.cps(2, :'cp_in', :'cp_out')), 'RD400', 'trips_invalid',
                       'checkpoints_passed is the number counted');

select throws_ok(format($$update trips.trips set checkpoints_passed = 1 where vehicle_id = %L and status = 'done'$$,
                        :'v1'),
                 '23514', null, 'the table refuses half a checkpoint count');
select throws_ok(format($$update trips.trips set arrival_odometer_m = -1 where vehicle_id = %L and status = 'done'$$,
                        :'v1'),
                 '23514', null, 'the table refuses a negative odometer');
select throws_ok(format($$insert into trips.trip_checkpoints(trip_id, tenant_id, idx, lat, lon) values (%L, %L, 1, 0, 0)$$,
                        :'t2_id', :'b'),
                 '23503', null, 'a checkpoint''s tenant is its trip''s');
select throws_ok(format($$insert into trips.trip_checkpoints(trip_id, tenant_id, idx, lat, lon, counted)
                          values (%L, %L, 1, 0, 0, true)$$, :'t2_id', :'a'),
                 '23514', null, 'the table refuses a checkpoint counted but not passed');
select throws_ok(format($$insert into trips.trip_checkpoints(trip_id, tenant_id, idx, lat, lon, passed_at)
                          values (%L, %L, 1, 0, 0, 'infinity')$$, :'t2_id', :'a'),
                 '23514', null, 'the table refuses a checkpoint passed at infinity');
select is((select row(p.prosecdef, has_function_privilege('rada_api', p.oid, 'execute'),
                      has_function_privilege('rada_worker', p.oid, 'execute'))::text
           from pg_proc p where p.oid = 'trips.trip_details_apply(uuid, jsonb)'::regprocedure),
          row(false, false, false)::text, 'the details helper is no definer and is granted to no process role');

select id as live_id from trips.trips where vehicle_id = :'v1' and status = 'live' \gset
delete from trips.trips where id = :'live_id';
select is((select count(*) from trips.trip_events where trip_id = :'live_id'), 0::bigint,
          'a deleted trip takes its events with it');

select * from finish();
