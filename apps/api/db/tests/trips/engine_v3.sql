-- Engine version 3 closes trips for version 2's reasons, and its trips reach the table: the writers and the table's
-- checks take version 3 under version 2's rules, and still refuse a version 3 trip that breaks them.
select plan(15);

select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.luhn_imei('35400239611300') as d1 \gset
select tap.mk_device(:'d1', :'a', 'assigned', 'KDC 003C');
select (fleet.vehicle_create(:'owner_a', :'a', 'KDC 003C', null)).id as v1 \gset
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'d1');
update fleet.vehicle_devices set effective_from = now() - interval '2 days' where vehicle_id = :'v1';
select date_trunc('hour', now()) - interval '5 hours' as t1 \gset

select is(trips.trip_reasons(3, '{"status": "done", "reason": "arrived"}'), '{}'::text[],
          'a version 3 Completed arrival has no reasons');
select is(trips.trip_reasons(3, '{"status": "short", "reason": "arrived", "reasons": ["too_short"]}'),
          array['too_short'], 'a version 3 Partial arrival keeps its failing reason');
select is(trips.trip_reasons(3, '{"status": "short", "reason": "returned_to_origin", "reasons": ["returned_to_origin"]}'),
          array['returned_to_origin'], 'a version 3 return to origin names itself');
select tap.throws_hint($$select trips.trip_reasons(3, '{"status": "short", "reason": "short_turn"}')$$,
                       'RD400', 'trips_invalid', 'version 3 has no version 1 close');
select tap.throws_hint($$select trips.trip_reasons(3, '{"status": "done", "reason": "timeout"}')$$,
                       'RD400', 'trips_invalid', 'a version 3 Completed trip arrived');
select tap.throws_hint($$select trips.trip_reasons(3, '{"status": "short", "reason": "timeout"}')$$,
                       'RD400', 'trips_invalid', 'a version 3 timeout says so in its reasons');

select is((select trips_written from trips.engine_apply(:'v1', '{}', :'t1'::timestamptz + interval '4 hours', 10, 3,
                   format('[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived", "route_key": "a-b"},
                            {"started_at": "%s", "ended_at": "%s", "status": "short", "reason": "timeout",
                             "reasons": ["timeout", "missing_last_checkpoint"], "route_key": "b-a"},
                            {"started_at": "%s", "status": "live", "route_key": "a-b-live"}]',
                          :'t1'::timestamptz, :'t1'::timestamptz + interval '1 hour',
                          :'t1'::timestamptz + interval '90 minutes', :'t1'::timestamptz + interval '3 hours',
                          :'t1'::timestamptz + interval '4 hours')::jsonb)),
          3, 'engine_apply writes version 3 trips');
select is((select array_agg(row(engine_version, status, close_reason, reasons)::text order by started_at)
           from trips.trips where vehicle_id = :'v1'),
          array[row(3, 'done', 'arrived', '{}'::text[])::text,
                row(3, 'short', 'timeout', array['timeout', 'missing_last_checkpoint'])::text,
                row(3, 'live', null::text, '{}'::text[])::text],
          'each version 3 trip keeps its version, its close and its reasons');
select is((select row(engine_version, cursor_time, cursor_seq)::text from trips.engine_states where vehicle_id = :'v1'),
          row(3, :'t1'::timestamptz + interval '4 hours', 10::bigint)::text,
          'the engine''s cursor moves past the batch under version 3');

select throws_ok(format($$update trips.trips set close_reason = 'short_turn', reasons = '{}'
                          where vehicle_id = %L and close_reason = 'timeout'$$, :'v1'),
                 '23514', null, 'the table refuses a version 3 trip with a version 1 close');
select throws_ok(format($$update trips.trips set reasons = '{}' where vehicle_id = %L and close_reason = 'timeout'$$,
                        :'v1'),
                 '23514', null, 'the table refuses a version 3 Partial that does not say why');
select throws_ok(format($$update trips.trips set close_reason = 'gap' where vehicle_id = %L and status = 'done'$$, :'v1'),
                 '23514', null, 'the table refuses a version 3 Completed trip that did not arrive');
select throws_ok(format($$update trips.trips set engine_version = 4 where vehicle_id = %L and status = 'done'$$, :'v1'),
                 '23514', null, 'the table refuses a close under a version it does not know');

select ok(trips.close_stale((select id from trips.trips where vehicle_id = :'v1' and status = 'live'),
                            :'t1'::timestamptz + interval '4 hours', null),
          'the stale job closes a version 3 trip');
select tap.throws_hint(format($$select trips.engine_apply(%L, '{}', %L, 11, 4,
                                     '[{"started_at": "%s", "ended_at": "%s", "status": "done", "reason": "arrived"}]')$$,
                              :'v1', :'t1'::timestamptz + interval '5 hours', :'t1'::timestamptz + interval '4 hours',
                              :'t1'::timestamptz + interval '5 hours'),
                       'RD400', 'trips_invalid', 'engine_apply refuses a version the database does not know');

select * from finish();
