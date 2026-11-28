-- The legacy history import (0045): the old listener's records written as legacy positions before the seam, a
-- tracker link moved back or added closed over that history, the live engine's cursor raised past it, and the
-- bounded replay's trips kept out of expected takings and payment alerts. Only a super with legacy_import runs it.
select plan(84);

select tap.mk_tenant('Legacy A') as a \gset
select tap.mk_tenant('Legacy B') as b \gset
select tap.mk_tenant('Legacy C') as c \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_user('owner_user') as owner_b \gset
select tap.mk_user('owner_user') as owner_c \gset
select tap.mk_member(:'a', :'owner_a', 'owner');
select tap.mk_member(:'b', :'owner_b', 'owner');
select tap.mk_member(:'c', :'owner_c', 'owner');
select tap.mk_user('staff', 'super') as super \gset
select tap.mk_user('staff', 'support') as support \gset
select tap.mk_device(tap.luhn_imei('35400239580100'), :'a') as dev \gset
select tap.mk_device(tap.luhn_imei('35400239580200'), :'a') as dev3 \gset
select tap.mk_device(tap.luhn_imei('35400239580500'), :'a') as dev5 \gset
select tap.mk_device(tap.luhn_imei('35400239580600'), :'a') as dev6 \gset
select tap.luhn_imei('35400239580900') as nodev \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDL 001L', null)).id as v1 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDL 002L', null)).id as v2 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDL 003L', null)).id as v3 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDL 004L', null)).id as v4 \gset
select (fleet.vehicle_create(:'owner_a', :'a', 'KDL 005L', null)).id as v5 \gset
select (fleet.vehicle_create(:'owner_b', :'b', 'KDL 101L', null)).id as vb \gset

select (date_trunc('day', now() at time zone 'UTC') - interval '10 days' + interval '8 hours') at time zone 'UTC'
    as t0 \gset
select now() - interval '2 days' as seam \gset
select * from telemetry.ingest_batch(:'dev', 'tap:1', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(:'seam'::timestamptz), tap.rec(:'seam'::timestamptz + interval '1 second')));
select fleet.vehicle_link_device(:'owner_a', :'a', :'v1', :'dev');
update fleet.vehicle_devices set effective_from = :'seam' where imei = :'dev';
select id as open_link from fleet.vehicle_devices where imei = :'dev' \gset

-- Who may run it: a super with legacy_import, never support staff or an owner.
select tap.throws_hint(format('select telemetry.legacy_seam(%L, %L)', :'support', :'dev'),
                       'RD403', 'permission_denied', 'support staff cannot read the seam');
select tap.throws_hint(format('select * from telemetry.legacy_import_batch(%L, %L, %L)', :'support', :'dev', '[]'),
                       'RD403', 'permission_denied', 'nor import');
select tap.throws_hint(format('select * from telemetry.legacy_import_batch(%L, %L, %L)', :'owner_a', :'dev', '[]'),
                       'RD403', 'not_staff', 'and an owner cannot import into their own fleet');
select tap.throws_hint(format('select * from telemetry.legacy_day_counts(%L, %L)', :'support', :'dev'),
                       'RD403', 'permission_denied', 'support cannot read the day counts');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'support', :'v1',
                              :'dev', :'t0'), 'RD403', 'permission_denied', 'nor move a link');
select tap.throws_hint(format('select * from trips.history_plan(%L, %L)', :'support', :'v1'),
                       'RD403', 'permission_denied', 'nor plan a replay');
select tap.throws_hint(format('select * from trips.history_positions(%L, %L, null)', :'support', :'v1'),
                       'RD403', 'permission_denied', 'nor read its positions');
select tap.throws_hint(format('select trips.history_apply(%L, %L, 1, %L)', :'support', :'v1', '[]'),
                       'RD403', 'permission_denied', 'nor write its trips');

-- The import.
select tap.throws_hint(format('select telemetry.legacy_seam(%L, %L)', :'super', '35400239'),
                       'RD400', 'imei_invalid', 'an IMEI is 15 digits');
select tap.throws_hint(format('select * from telemetry.legacy_import_batch(%L, %L, %L)', :'super', :'nodev', '[]'),
                       'RD404', 'device_unknown', 'a device not in inventory is refused');
select tap.throws_hint(format('select * from telemetry.legacy_import_batch(%L, %L, %L)', :'super', :'dev', '{}'),
                       'RD400', 'records_invalid', 'the records are an array');
select tap.throws_hint(format('select * from telemetry.legacy_import_batch(%L, %L, %L)', :'super', :'dev',
                              (select jsonb_agg(tap.rec(:'t0'::timestamptz)) from generate_series(1, 1001))),
                       'RD400', 'batch_too_large', 'at most 1000 per batch');
select tap.throws_hint(format('select * from telemetry.legacy_import_batch(%L, %L, %L)', :'super', :'dev',
                              jsonb_build_array(tap.rec(:'t0'::timestamptz) || '{"time": "not a time"}')),
                       'RD400', 'records_invalid', 'a malformed record is refused, not stored');
select is(telemetry.legacy_seam(:'super', :'dev'), :'seam'::timestamptz, 'the seam is the first native position');

select jsonb_build_array(
    tap.rec(:'t0'::timestamptz),
    tap.rec(:'t0'::timestamptz + interval '1 hour')
        || jsonb_build_object('received', :'t0'::timestamptz + interval '1 hour 5 seconds'),
    tap.rec(:'t0'::timestamptz + interval '2 hours', -1.31, 36.81),
    tap.rec(:'seam'::timestamptz),
    tap.rec(now() - interval '61 days'),
    tap.rec(:'t0'::timestamptz + interval '3 hours', 100)) as batch \gset
select is((select row(inserted, duplicates, rejected)::text
           from telemetry.legacy_import_batch(:'super', :'dev', :'batch')), '(3,0,3)',
          'three rows go in; one at the seam, one past the 60-day window and one off the map are rejected');
select is((select row(inserted, duplicates, rejected)::text
           from telemetry.legacy_import_batch(:'super', :'dev', :'batch')), '(0,3,3)',
          'a rerun inserts nothing and counts the three as duplicates');
select is((select count(*) from telemetry.positions where imei = :'dev' and source = 'legacy'), 3::bigint,
          'three legacy rows are stored');
select is((select count(*) from telemetry.positions where imei = :'dev' and source = 'legacy' and time >= :'seam'),
          0::bigint, 'none at or after the seam');
select is((select count(*) from telemetry.positions where imei = :'dev' and source = 'legacy'
           and (quarantined or tenant_id is distinct from :'a'::uuid)), 0::bigint,
          'never quarantined, and stamped with the device''s fleet');
select is((select received_at from telemetry.positions where imei = :'dev' and time = :'t0'::timestamptz + interval '1 hour'),
          :'t0'::timestamptz + interval '1 hour 5 seconds', 'received_at is the old listener''s receive time');
select is((select received_at from telemetry.positions where imei = :'dev' and time = :'t0'::timestamptz),
          :'t0'::timestamptz, 'or the record''s time when it has none');
select is(telemetry.legacy_seam(:'super', :'dev'), :'seam'::timestamptz, 'legacy rows never move the seam');
select is((select time from telemetry.latest where imei = :'dev'), :'seam'::timestamptz + interval '1 second',
          'the live card keeps the newest native report');
select is((select count(*) from audit.log where what = 'telemetry.legacy_imported' and actor = :'super'
           and tenant = :'a' and meta ->> 'imei' = :'dev'), 2::bigint,
          'each import call writes one audit row, and a refused one none');
select is((select meta ->> 'inserted' from audit.log where what = 'telemetry.legacy_imported'
           and meta ->> 'imei' = :'dev' order by id limit 1), '3', 'with what it wrote');
select is((select array_agg(row(legacy, native)::text order by day) from telemetry.legacy_day_counts(:'super', :'dev')),
          array['(3,0)', '(0,2)'], 'the day counts show the legacy day and the native day apart');

-- Moving the open link back.
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, null, null, null)', :'super', :'v1', :'dev'),
                       'RD400', 'from_invalid', 'a link needs a start');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, %L)', :'super', :'v1', :'dev',
                              :'t0', now() + interval '1 day'), 'RD400', 'commissioned_invalid',
                       'a commissioning date in the future is refused');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super',
                              gen_random_uuid(), :'dev', :'t0'), 'RD404', 'vehicle_not_found', 'an unknown vehicle');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super', :'vb',
                              :'dev', :'t0'), 'RD409', 'tenant_mismatch', 'a tracker never joins another fleet''s vehicle');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super', :'v1', :'dev',
                              :'t0'::timestamptz - interval '1 second'), 'RD400', 'from_before_first_legacy',
                       'a link never starts before the first legacy record');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super', :'v1', :'dev',
                              :'seam'), 'RD400', 'from_after_seam', 'nor at the first native one');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super', :'v2', :'dev',
                              :'t0'), 'RD409', 'open_link_mismatch', 'a move needs the vehicle''s open link to be this device');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, operating_day)
values (:'a', :'v1', 'done', :'t0'::timestamptz + interval '30 minutes', :'t0'::timestamptz + interval '50 minutes',
        'arrived', core.operating_day(:'t0'::timestamptz))
returning id as early_trip \gset
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super', :'v1', :'dev',
                              :'t0'), 'RD409', 'trips_exist', 'a trip inside the span blocks the move');
delete from trips.trips where id = :'early_trip';
select is((select count(*) from trips.engine_states where vehicle_id = :'v1'), 0::bigint,
          'the vehicle has never been served by the engine');

select is(fleet.legacy_backdate_link(:'super', :'v1', :'dev', :'t0', null, :'t0'), :'open_link'::uuid,
          'the move returns the open link');
select is((select row(effective_from, effective_to)::text from fleet.vehicle_devices where id = :'open_link'),
          row(:'t0'::timestamptz, null::timestamptz)::text, 'which now starts at the first legacy record');
select is((select row(imei, from_at, until)::text from trips.history_spans where vehicle_id = :'v1'),
          row(:'dev', :'t0'::timestamptz, :'seam'::timestamptz)::text,
          'the history span runs from the new start to the old one');
select is((select row(state, cursor_time, cursor_seq)::text from trips.engine_states where vehicle_id = :'v1'),
          row('{}'::jsonb, :'seam'::timestamptz - interval '1 microsecond', 0)::text,
          'the engine gets a row, its cursor just before the old start');
select is((select after from trips.engine_work_list(1000) where vehicle_id = :'v1'),
          :'seam'::timestamptz - interval '1 microsecond', 'so the live engine resumes at the seam, never in history');
select is((select commissioned_at from devices.devices where imei = :'dev'), :'t0'::timestamptz,
          'the commissioning date is set');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, null, null)', :'super', :'v1', :'dev',
                              :'t0'), 'RD409', 'already_backdated', 'a second identical move is refused');
select is((select count(*) from audit.log where what = 'fleet.link_backdated' and actor = :'super'
           and meta ->> 'vehicle' = :'v1'), 1::bigint, 'the move is audited once');
select is((select (meta ->> 'was_from')::timestamptz from audit.log where what = 'fleet.link_backdated'
           and meta ->> 'vehicle' = :'v1'), :'seam'::timestamptz, 'with the start it replaced');

-- A closed link for a tracker that has since gone.
select * from telemetry.ingest_batch(:'dev3', 'tap:3', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(now() - interval '1 day')));
select is((select row(inserted, duplicates, rejected)::text
           from telemetry.legacy_import_batch(:'super', :'dev3', jsonb_build_array(
               tap.rec(:'t0'::timestamptz + interval '1 day'),
               tap.rec(:'t0'::timestamptz + interval '1 day 1 hour'),
               tap.rec(:'t0'::timestamptz + interval '2 days'))))::text, '(3,0,0)', 'the second tracker''s history goes in');
select :'t0'::timestamptz + interval '1 day' as c_from \gset
select :'t0'::timestamptz + interval '1 day 1 hour 1 second' as c_to \gset
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v3', :'dev3',
                              :'c_from', :'c_from'), 'RD400', 'to_invalid', 'a closed link ends after it starts');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v3', :'dev3',
                              :'c_from', now() - interval '1 day' + interval '1 second'), 'RD400', 'to_invalid',
                       'and before the tracker''s first native record');
select fleet.legacy_backdate_link(:'super', :'v3', :'dev3', :'c_from', :'c_to', null) as closed_link \gset
select is((select row(vehicle_id, imei, effective_from, effective_to, linked_by)::text
           from fleet.vehicle_devices where id = :'closed_link'),
          row(:'v3'::uuid, :'dev3', :'c_from'::timestamptz, :'c_to'::timestamptz, :'super'::uuid)::text,
          'the closed link is added, linked by the super');
select is((select cursor_time from trips.engine_states where vehicle_id = :'v3'), :'c_to'::timestamptz,
          'the engine''s cursor sits at its end');
select is((select count(*) from trips.engine_work_list(1000) where vehicle_id = :'v3'), 0::bigint,
          'so the live engine never serves the closed link');
select is((select commissioned_at from devices.devices where imei = :'dev3'), null::timestamptz,
          'a blank commissioning date stays blank');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v3', :'dev3',
                              :'c_from', :'c_to'), 'RD409', 'already_backdated', 'the same closed link twice is refused');
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v4', :'dev3',
                              :'c_from', :'c_from'::timestamptz + interval '30 minutes'), 'RD409', 'link_overlap',
                       'one tracker is never on two vehicles at once');
select lives_ok(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v3', :'dev3',
                       :'t0'::timestamptz + interval '2 days', :'t0'::timestamptz + interval '2 days 1 second'),
                'a later window of the same tracker is not held back by the history before it');
select is((select row(from_at, until)::text from trips.history_spans where vehicle_id = :'v3'),
          row(:'c_from'::timestamptz, :'t0'::timestamptz + interval '2 days 1 second')::text,
          'and widens the span');

-- engine_behind: an earlier link with positions the engine has not read.
insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to, linked_by)
values (:'a', :'v5', :'dev5', :'t0'::timestamptz + interval '6 days', :'t0'::timestamptz + interval '7 days', :'owner_a');
select * from telemetry.ingest_batch(:'dev5', 'tap:5', decode('0801', 'hex'),
    jsonb_build_array(tap.rec(:'t0'::timestamptz + interval '6 days 1 hour')));
select * from telemetry.legacy_import_batch(:'super', :'dev6',
    jsonb_build_array(tap.rec(:'t0'::timestamptz + interval '7 days 1 hour')));
select tap.throws_hint(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v5', :'dev6',
                              :'t0'::timestamptz + interval '7 days 1 hour',
                              :'t0'::timestamptz + interval '7 days 1 hour 1 second'),
                       'RD409', 'engine_behind', 'the cursor is never raised over positions the engine has not read');
insert into trips.engine_states(vehicle_id, tenant_id, cursor_time, cursor_seq)
values (:'v5', :'a', :'t0'::timestamptz + interval '6 days 1 hour', 1);
select lives_ok(format('select fleet.legacy_backdate_link(%L, %L, %L, %L, %L, null)', :'super', :'v5', :'dev6',
                       :'t0'::timestamptz + interval '7 days 1 hour', :'t0'::timestamptz + interval '7 days 1 hour 1 second'),
                'once the engine has read them, the link is added');

-- The bounded replay.
select tap.throws_hint(format('select * from trips.history_plan(%L, %L)', :'super', :'v1'),
                       'RD409', 'zones_unpublished', 'the replay needs published zones');
select tap.throws_hint(format('select * from trips.history_plan(%L, %L)', :'super', :'v2'),
                       'RD404', 'history_none', 'and a history span');
select fleet.zone_upsert(:'owner_a', :'a', null, 'Town', -1.3, 36.8, 200, true);
select fleet.zone_set_publish(:'owner_a', :'a');
select is((select row(tenant_id, imei, from_at, until, zone_set_version)::text from trips.history_plan(:'super', :'v1')),
          row(:'a'::uuid, :'dev', :'t0'::timestamptz, :'seam'::timestamptz, 1)::text,
          'the plan is the span, its tracker and the published zones');
select is((select count(*) from trips.history_positions(:'super', :'v1', null)), 3::bigint,
          'the replay reads the three legacy rows and nothing from the seam on');
select is((select count(*) from trips.history_positions(:'super', :'v1', null, 2)), 2::bigint, 'a page holds the limit');
select is((select min(time) from trips.history_positions(:'super', :'v1', :'t0'::timestamptz + interval '1 hour')),
          :'t0'::timestamptz + interval '2 hours', 'after is exclusive');

select jsonb_build_object('status', 'done', 'reason', 'arrived', 'route_key', 'r1', 'start_zone', 'Town',
                          'end_zone', 'Town', 'started_at', :'t0'::timestamptz,
                          'ended_at', :'t0'::timestamptz + interval '40 minutes', 'distance_m', 9000,
                          'duration_s', 2400, 'zone_set_version', 1) as h1 \gset
select jsonb_build_object('status', 'short', 'reason', 'gap', 'reasons', jsonb_build_array('gap'), 'started_at', :'t0'::timestamptz + interval '1 hour',
                          'ended_at', :'t0'::timestamptz + interval '2 hours', 'departure_odometer_m', 1000,
                          'events', jsonb_build_array(jsonb_build_object('type', 'departed',
                                                                         'at', :'t0'::timestamptz + interval '1 hour'))) as h2 \gset
select jsonb_build_array(jsonb_build_object('zone', 'Town', 'exited_at', :'t0'::timestamptz + interval '45 minutes',
                                            'returned_at', :'t0'::timestamptz + interval '50 minutes',
                                            'distance_m', 700)) as hx \gset
select tap.throws_hint(format('select trips.history_apply(%L, %L, 1, %L)', :'super', :'v1',
                              jsonb_build_array(:'h1'::jsonb || jsonb_build_object('status', 'live'))),
                       'RD400', 'trips_invalid', 'only closed trips are written');
select tap.throws_hint(format('select trips.history_apply(%L, %L, 1, %L)', :'super', :'v1',
                              jsonb_build_array(:'h1'::jsonb || jsonb_build_object('ended_at', :'t0'))),
                       'RD400', 'trip_times_invalid', 'a trip ends after it starts');
select tap.throws_hint(format('select trips.history_apply(%L, %L, 1, %L)', :'super', :'v1',
                              jsonb_build_array(:'h1'::jsonb || jsonb_build_object('started_at',
                                  :'t0'::timestamptz - interval '1 minute'))),
                       'RD409', 'outside_history', 'and inside the span');
select tap.throws_hint(format('select trips.history_apply(%L, %L, 2, %L)', :'super', :'v1',
                              jsonb_build_array(:'h2'::jsonb || jsonb_build_object('ended_at', :'seam'::timestamptz
                                  + interval '1 second'))),
                       'RD409', 'outside_history', 'never running into the live engine''s time');
select tap.throws_hint(format('select trips.history_apply(%L, %L, 2, %L, %L)', :'super', :'v1', '[]',
                              jsonb_build_array(jsonb_build_object('zone', 'Town', 'exited_at', :'seam'::timestamptz
                                  - interval '5 minutes', 'returned_at', :'seam'::timestamptz + interval '1 second',
                                  'distance_m', 0))),
                       'RD409', 'outside_history', 'an excursion never runs into the live engine''s time either');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, operating_day)
values (:'a', :'v1', 'live', :'t0', core.operating_day(:'t0'::timestamptz))
returning id as live_trip \gset
select tap.throws_hint(format('select trips.history_apply(%L, %L, 1, %L)', :'super', :'v1', jsonb_build_array(:'h1'::jsonb)),
                       'RD409', 'live_trip_conflict', 'a live trip is never overwritten');
delete from trips.trips where id = :'live_trip';
select is(trips.history_apply(:'super', :'v1', 2, jsonb_build_array(:'h1'::jsonb, :'h2'::jsonb), :'hx'), 2,
          'two history trips are written');
select is(trips.history_apply(:'super', :'v1', 2, jsonb_build_array(:'h1'::jsonb, :'h2'::jsonb), :'hx'), 2,
          'a rerun rewrites them');
select is((select array_agg(row(imei, status, close_reason, engine_version, stale_close)::text order by started_at)
           from trips.trips where vehicle_id = :'v1'),
          array[row(:'dev', 'done', 'arrived', 2, false)::text, row(:'dev', 'short', 'gap', 2, false)::text],
          'once each, on the tracker of the link at their start');
select is((select row(t.departure_odometer_m, (select count(*) from trips.trip_events e where e.trip_id = t.id))::text
           from trips.trips t where t.vehicle_id = :'v1' and t.close_reason = 'gap'),
          row(1000, 1)::text, 'a history trip keeps its details and its events, once');
select is((select array_agg(row(e.tenant_id, e.returned_at, e.distance_m, e.engine_version)::text)
           from trips.excursions e where e.vehicle_id = :'v1'),
          array[row(:'a'::uuid, :'t0'::timestamptz + interval '50 minutes', 700, 2)::text],
          'a history excursion is written once, under the vehicle''s tenant');
select is((select row(count(*), max(meta ->> 'excursions'))::text from audit.log
           where what = 'trips.history_applied' and actor = :'super' and meta ->> 'vehicle' = :'v1'),
          row(2::bigint, '1')::text, 'each write is audited with its excursions, a refused one is not');
select is((select row(cursor_time, cursor_seq)::text from trips.engine_states where vehicle_id = :'v1'),
          row(:'seam'::timestamptz - interval '1 microsecond', 0)::text, 'the replay never moves the live cursor');

-- History trips are kept out of the money.
select ok(trips.is_history(:'v1', :'t0'), 'a trip at the span''s start is history');
select ok(not trips.is_history(:'v1', :'seam'), 'one at its end is not');
update trips.trips set taken_cents = 100000 where vehicle_id = :'v1' and started_at = :'t0';
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, close_reason, route_key, taken_cents,
                        operating_day)
select :'a', :'v2', 'done', :'t0'::timestamptz + make_interval(days => d),
       :'t0'::timestamptz + make_interval(days => d) + interval '40 minutes', 'arrived', 'r1', 2000 + 2000 * d,
       core.operating_day(:'t0'::timestamptz + make_interval(days => d))
from generate_series(1, 2) d;
select trips.job_refresh_expected_takings(28, 2);
select is((select row(n, median_cents)::text from trips.expected_takings where tenant_id = :'a' and route_key = 'r1'),
          '(2,5000)', 'expected takings are cut from the live trips only');
select is((select expected_cents from trips.trips where vehicle_id = :'v1' and started_at = :'t0'), null::integer,
          'and a history trip is never stamped with them');

select (fleet.vehicle_create(:'owner_c', :'c', 'KDL 201L', null)).id as vh \gset
select (fleet.vehicle_create(:'owner_c', :'c', 'KDL 202L', null)).id as vl \gset
select fleet.vehicle_set_payment_target(:'owner_c', :'c', :'vh', 'till', '174379');
select fleet.vehicle_set_payment_target(:'owner_c', :'c', :'vl', 'till', '174380');
update fleet.vehicle_payment_targets set effective_from = now() - interval '3 days' where vehicle_id in (:'vh', :'vl');
insert into trips.history_spans(vehicle_id, imei, from_at, until)
values (:'vh', :'nodev', now() - interval '6 hours', now() - interval '1 hour');
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason, operating_day)
select :'c', v, 'done', now() - interval '170 minutes', now() - interval '120 minutes', 'stage-town', 'arrived',
       core.operating_day(now() - interval '170 minutes')
from unnest(array[:'vh', :'vl']::uuid[]) v;
set role rada_worker;
select is((select row(no_payment, low_payment, target_missing, waiting)::text from alerts.job_trip_payment_alerts()),
          '(0,0,0,1)', 'only the live trip is judged for a payment alert, never the history one');
reset role;

-- fleet.legacy_backdate_link reads the first legacy fix and the seam as two separate minima, so each one stops at
-- the first row of its source instead of reading every fix the device ever sent. One aggregate with filters over
-- both sources cannot stop, and scanned the whole history on every call.
select tap.luhn_imei('35400239565100') as dplan \gset
select tap.mk_device(:'dplan', :'a', 'assigned', 'KDL 301L');
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, source)
select :'dplan', now() - interval '20 days' + (g * interval '1 second'), :'a', -1.3, 36.8, '{}', md5(g::text)::uuid,
       case when g <= 1500 then 'legacy' else 'native' end
from generate_series(1, 3000) g;
analyze telemetry.positions;
select tap.explain_text(format($q$select (select min(p.time) from telemetry.positions p
                                         where p.imei = %L and p.source = 'legacy'),
                                        (select min(p.time) from telemetry.positions p
                                         where p.imei = %L and p.source = 'native')$q$,
                               :'dplan', :'dplan')) as seam_plan \gset
select ok(:'seam_plan' like '%Limit%' and :'seam_plan' like '%Index Scan%' and :'seam_plan' not like '%Seq Scan%'
          and :'seam_plan' not like '%Aggregate%',
          'the first legacy fix and the seam each stop at one row on the (imei, time) index: '
          || replace(:'seam_plan', chr(10), ' | '));


-- telemetry.legacy_day_counts takes each day's total from positions_dedupe and its legacy share from
-- positions_legacy_first, both of which lead with (imei, time), and subtracts for native. source is in neither
-- index, so counting it directly fetched every fix of the device's history from the heap and sorted them.
select tap.luhn_imei('35400239565200') as dcount \gset
select tap.mk_device(:'dcount', :'a', 'assigned', 'KDL 302L');
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, source)
select :'dcount', now() - interval '30 days' + (g * interval '7 minutes'), :'a', -1.3, 36.8, '{}',
       md5('c' || g::text)::uuid,
       case when g <= 2000 then 'legacy' else 'native' end
from generate_series(1, 4000) g;
analyze telemetry.positions;
-- Both of the scan methods that read the heap are ruled out for this check, because the fixture's rows were
-- written by this very transaction: no page holding them can be all-visible yet, so the planner costs an
-- index-only scan as though every row needed a heap fetch and takes a bitmap heap scan instead. What the guard
-- proves is that the two indexes carry every column the counts ask for, which is what keeps the read off the
-- heap once the pages are visible. The legacy index is named after the partition it sits on - a partition
-- inherits the parent's index under a name Postgres picks - so the default partition's copy is what the plan
-- names here.
set local enable_seqscan = off;
set local enable_bitmapscan = off;
select tap.explain_text(format($q$with total as (
                                      select (p.time at time zone 'UTC')::date as day, count(*)::integer as fixes
                                      from telemetry.positions p where p.imei = %L group by 1
                                  ), legacy as (
                                      select (p.time at time zone 'UTC')::date as day, count(*)::integer as fixes
                                      from telemetry.positions p where p.imei = %L and p.source = 'legacy' group by 1
                                  )
                                  select t.day, coalesce(l.fixes, 0), t.fixes - coalesce(l.fixes, 0)
                                  from total t left join legacy l on l.day = t.day order by t.day$q$,
                               :'dcount', :'dcount')) as count_plan \gset
reset enable_seqscan;
reset enable_bitmapscan;
select ok(:'count_plan' like '%Index Only Scan%' and :'count_plan' like '%legacy_first%'
          and :'count_plan' not like '%Heap%' and :'count_plan' not like '%Seq Scan%',
          'the day counts are answered from the indexes alone, no column fetched from the heap: '
          || replace(:'count_plan', chr(10), ' | '));

-- And the first legacy fix of a device that never had an import stops at the partial index instead of walking the
-- device's whole native history to find nothing, which is the error path of fleet.legacy_backdate_link.
select tap.luhn_imei('35400239565300') as dnone \gset
select tap.mk_device(:'dnone', :'a', 'assigned', 'KDL 303L');
insert into telemetry.positions(imei, time, tenant_id, lat, lon, io, io_hash, source)
select :'dnone', now() - interval '10 days' + (g * interval '1 second'), :'a', -1.3, 36.8, '{}',
       md5('n' || g::text)::uuid, 'native'
from generate_series(1, 4000) g;
analyze telemetry.positions;
select tap.explain_text(format($q$select min(p.time) from telemetry.positions p
                                  where p.imei = %L and p.source = 'legacy'$q$, :'dnone')) as none_plan \gset
select ok(:'none_plan' like '%legacy_first%' and :'none_plan' like '%Limit%'
          and :'none_plan' not like '%Seq Scan%',
          'a device with no import answers from_before_first_legacy off the partial index: '
          || replace(:'none_plan', chr(10), ' | '));

select * from finish();
