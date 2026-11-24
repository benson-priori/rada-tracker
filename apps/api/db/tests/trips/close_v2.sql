-- Engine version 2's closes: close_reason keeps the transition, reasons holds every failing reason, each version
-- accepts only its own closes, and returned_to_origin is a paid run as short_turn was. The writers and the table's
-- checks agree, so a close no writer accepts cannot be put in by hand either.
select plan(26);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611200') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDC 001A');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 001A', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id = :'v1';
select date_trunc('hour', now()) - interval '5 hours' as t1 \gset

select is(trips.trip_reasons(2, '{"status": "done", "reason": "arrived"}'), '{}'::text[],
          'a Completed arrival has no reasons');
select is(trips.trip_reasons(2, '{"status": "short", "reason": "arrived", "reasons": ["too_short", "km_out_of_range"]}'),
          array['too_short', 'km_out_of_range'], 'a Partial arrival keeps every failing reason, in order');
select is(trips.trip_reasons(2, '{"status": "short", "reason": "returned_to_origin", "reasons": ["returned_to_origin"]}'),
          array['returned_to_origin'], 'a return to origin names itself');
select is(trips.trip_reasons(1, '{"status": "short", "reason": "short_turn"}'), '{}'::text[],
          'version 1 closes keep working, with no reasons');
select is(trips.trip_reasons(2, '{"status": "live", "reason": "arrived"}'), '{}'::text[], 'a live trip has no reasons');

select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "short_turn"}')$$,
                       'RD400', 'trips_invalid', 'version 2 has no short_turn');
select tap.throws_hint($$select trips.trip_reasons(1, '{"status": "short", "reason": "timeout"}')$$,
                       'RD400', 'trips_invalid', 'version 1 has no timeout');
select tap.throws_hint($$select trips.trip_reasons(4, '{"status": "done", "reason": "arrived"}')$$,
                       'RD400', 'trips_invalid', 'an engine version the database does not know is refused');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "stale", "reasons": []}')$$,
                       'RD400', 'trips_invalid', 'stale is still the job''s reason, not the engine''s');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "timeout"}')$$,
                       'RD400', 'trips_invalid', 'a timeout says so in its reasons');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "arrived"}')$$,
                       'RD400', 'trips_invalid', 'a Partial arrival names a failed check');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "done", "reason": "arrived", "reasons": ["too_long"]}')$$,
                       'RD400', 'trips_invalid', 'a Completed trip has no failing reason');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "done", "reason": "timeout"}')$$,
                       'RD400', 'trips_invalid', 'a Completed trip arrived');
select tap.throws_hint($$select trips.trip_reasons(1, '{"status": "short", "reason": "gap", "reasons": ["gap"]}')$$,
                       'RD400', 'trips_invalid', 'version 1 trips carry no reasons');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "gap", "reasons": ["gap", "late"]}')$$,
                       'RD400', 'trips_invalid', 'an unknown reason is refused');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "gap", "reasons": ["gap", "gap"]}')$$,
                       'RD400', 'trips_invalid', 'a reason is named once');
select tap.throws_hint($$select trips.trip_reasons(2, '{"status": "short", "reason": "gap", "reasons": "gap"}')$$,
                       'RD400', 'trips_invalid', 'reasons is an array');

select is((select trips_written from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '4 hours', 10, 2,
                   format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived", "route_key": "a-b"},
                            {"started_at": "%s", "ended_at": "%s", "status": "short", "reason": "timeout",
                             "reasons": ["timeout", "missing_last_checkpoint"], "route_key": "b-a"},
                            {"started_at": "%s", "status": "live", "route_key": "a-b-live"}]',
                          :'t1'::timestamptz, :'t1'::timestamptz + interval '1 hour',
                          :'t1'::timestamptz + interval '90 minutes', :'t1'::timestamptz + interval '3 hours',
                          :'t1'::timestamptz + interval '4 hours')::jsonb)),
          3, 'engine_apply writes version 2 trips');
select is((select array_agg(row(engine_version, status, close_reason, reasons)::text order by started_at)
           from trips.trips where vehicle_id = :'v1'),
          array[row(2, 'done', 'arrived', '{}'::text[])::text,
                row(2, 'short', 'timeout', array['timeout', 'missing_last_checkpoint'])::text,
                row(2, 'live', null::text, '{}'::text[])::text],
          'each trip keeps its version, its close and its reasons');
select ok(trips.close_stale((select id from trips.trips where vehicle_id = :'v1' and status = 'live'),
                            :'t1'::timestamptz + interval '4 hours', null),
          'the stale job still closes a version 2 trip');

select is(array[trips.is_paid_run('arrived'), trips.is_paid_run('returned_to_origin'), trips.is_paid_run('short_turn'),
                trips.is_paid_run('timeout'), trips.is_paid_run('off_route_end'), trips.is_paid_run('gap')],
          array[true, true, true, false, false, false],
          'arrived and returned_to_origin are paid under version 2, short_turn still under version 1');

select throws_ok(format($$update trips.trips set engine_version = 1 where vehicle_id = %L and close_reason = 'timeout'$$,
                        :'v1'),
                 '23514', null, 'the table refuses a version 1 trip with a version 2 close');
select throws_ok(format($$update trips.trips set reasons = '{too_short}' where vehicle_id = %L and status = 'done'$$,
                        :'v1'),
                 '23514', null, 'the table refuses reasons on a Completed trip');
select throws_ok(format($$update trips.trips set reasons = '{}' where vehicle_id = %L and close_reason = 'timeout'$$,
                        :'v1'),
                 '23514', null, 'the table refuses a version 2 Partial that does not say why');
select throws_ok(format($$update trips.trips set reasons = '{late}' where vehicle_id = %L and close_reason = 'timeout'$$,
                        :'v1'),
                 '23514', null, 'the table refuses an unknown reason');
select throws_ok(format($$update trips.trips set close_reason = 'gap' where vehicle_id = %L and status = 'done'$$, :'v1'),
                 '23514', null, 'the table refuses a version 2 Completed trip that did not arrive');

select * from finish();
