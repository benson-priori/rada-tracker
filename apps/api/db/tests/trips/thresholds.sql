-- The state machine's thresholds: one row per version, the newest in force, only a staff super changes them, a
-- change against an old version is refused, and no version is ever edited.
select plan(55);

select tap.mk_user('staff', 'super') as sup \gset
select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_tenant('A') as a \gset
select tap.mk_user('owner_user') as owner_a \gset
select tap.mk_member(:'a', :'owner_a', 'owner');

select is((trips.thresholds_active()).version, 1, 'version 1 is in force at the start');
select is(row((trips.thresholds_active()).zone_debounce_pings, (trips.thresholds_active()).max_hdop,
              (trips.thresholds_active()).stop_min_s, (trips.thresholds_active()).timeout_factor)::text,
          row(2, null::numeric, 20, 2.0)::text, 'version 1 holds the study''s starting values');
select is(array(select a.attname::text from pg_attribute a
                where a.attrelid = 'trips.engine_thresholds'::regclass and a.attnum > 0 and not a.attisdropped
                order by a.attnum),
          array['version', 'zone_debounce_pings', 'stopped_below_kmh', 'first_checkpoint_window_s', 'confirm_travel_m',
                'timeout_fallback_s', 'min_sats', 'max_hdop', 'jump_kmh', 'jump_min_m', 'max_gap_s', 'stop_min_s',
                'checkpoint_radius_m', 'checkpoint_ratio_completed', 'duration_low_factor', 'duration_high_factor',
                'km_range_fraction', 'timeout_factor', 'note', 'created_by', 'created_at',
                'loop_max_m', 'loop_merge_s', 'norm_band_hours', 'norm_min_trips', 'arrive_min_stay_s',
                'arrive_stay_m', 'park_radius_m', 'edge_m'],
          'the worker reads exactly the columns it was told');
select is(row((trips.thresholds_active()).loop_max_m, (trips.thresholds_active()).loop_merge_s)::text,
          row(1500::numeric, 900)::text,
          'and engine version 3''s loop thresholds start at 1500 m and 900 s (0062)');
select is(row((trips.thresholds_active()).norm_band_hours, (trips.thresholds_active()).norm_min_trips)::text,
          row(array[5, 10, 16, 20]::smallint[], 5)::text,
          'and the route norms start with bands from 05, 10, 16 and 20 and a minimum of 5 trips (0063)');
select is((select array_agg(row(version, arrive_min_stay_s, arrive_stay_m)::text order by version)
           from trips.engine_thresholds),
          array[row(1, 0, 50::numeric)::text],
          'and the arrival stay is off on every version: 0 s within 50 m, so 0078 changes no trip');
select is((select array_agg(row(version, park_radius_m, edge_m)::text order by version) from trips.engine_thresholds),
          array[row(1, 0::numeric, 0::numeric)::text],
          'and yard moves and terminus edges are off on every version: 0 m, so 0080 changes no trip');

select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 1, '{"min_sats": 5}')$$, :'ops'),
                       'RD403', 'permission_denied', 'ops staff cannot set thresholds');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 1, '{"min_sats": 5}')$$, :'owner_a'),
                       'RD403', 'not_staff', 'an owner cannot set thresholds');
select tap.throws_hint(format($$select * from trips.thresholds_list(%L)$$, :'ops'),
                       'RD403', 'permission_denied', 'ops staff cannot list thresholds');

select is((select row(version, changed)::text from trips.thresholds_set(:'sup', 1, '{"min_sats": 4, "max_gap_s": 1800}'))
          , row(1, false)::text, 'setting the values already in force writes nothing');
select is((select row(version, changed)::text
           from trips.thresholds_set(:'sup', 1, '{"min_sats": 5, "max_hdop": 2.5, "confirm_travel_m": 800}',
                                     'fewer phantom trips')),
          row(2, true)::text, 'a change is a new version');
select is(row((trips.thresholds_active()).version, (trips.thresholds_active()).min_sats,
              (trips.thresholds_active()).max_hdop, (trips.thresholds_active()).confirm_travel_m,
              (trips.thresholds_active()).jump_kmh, (trips.thresholds_active()).created_by)::text,
          row(2, 5, 2.5, 800::numeric, 180::numeric, :'sup'::uuid)::text,
          'the new version is in force: the changed values set, the rest carried over, the super named');
select is((select meta from audit.log where what = 'trips.thresholds_set' order by id desc limit 1),
          jsonb_build_object('from', 1, 'to', 2, 'note', 'fewer phantom trips', 'requeued', 0,
                             'changes', jsonb_build_object('min_sats', jsonb_build_array(4, 5),
                                                           'max_hdop', jsonb_build_array(null, 2.5),
                                                           'confirm_travel_m', jsonb_build_array(1000, 800))),
          'the audit row has each changed threshold, old and new');
select is((select row(version, changed)::text from trips.thresholds_set(:'sup', 2, '{"max_hdop": null}')),
          row(3, true)::text, 'max_hdop null turns the HDOP check off');
select is((trips.thresholds_active()).max_hdop, null, 'the HDOP check is off in version 3');

select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 2, '{"min_sats": 6}')$$, :'sup'),
                       'RD409', 'thresholds_stale', 'a change against an old version is refused');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"version": 9}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'version is not a threshold');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"min_satellites": 6}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'an unknown name is refused');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"min_sats": "6"}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a value is a JSON number');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"jump_kmh": null}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'only max_hdop may be null');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"min_sats": 4.5}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a whole-number threshold takes no fraction');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"stopped_below_kmh": 90}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a value outside its range is refused');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 3, '{"duration_high_factor": 3}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'the timeout factor stays at or above the long-trip factor');

select is((select array_agg(version order by version desc) from trips.thresholds_list(:'sup')), array[3, 2, 1],
          'the list is newest first');
select is((select array_agg(version order by version desc) from trips.thresholds_list(:'sup', 3, 1)), array[2],
          'the list pages by version');

select tap.throws_hint($$update trips.engine_thresholds set min_sats = 9 where version = 1$$,
                       'RD403', 'thresholds_immutable', 'a version is never edited');
select tap.throws_hint($$delete from trips.engine_thresholds where version = 3$$,
                       'RD403', 'thresholds_immutable', 'a version is never deleted');

select is((select row(version, changed)::text
           from trips.thresholds_set(:'sup', 3, '{"norm_band_hours": [0, 6, 12, 18, 22], "norm_min_trips": 3}')),
          row(4, true)::text, 'the norm bands are set as a list of start hours');
select is(row((trips.thresholds_active()).norm_band_hours, (trips.thresholds_active()).norm_min_trips)::text,
          row(array[0, 6, 12, 18, 22]::smallint[], 3)::text, 'and the new bands and minimum are in force');
select is((select meta -> 'changes' from audit.log where what = 'trips.thresholds_set' order by id desc limit 1),
          jsonb_build_object('norm_band_hours', jsonb_build_array(jsonb_build_array(5, 10, 16, 20),
                                                                  jsonb_build_array(0, 6, 12, 18, 22)),
                             'norm_min_trips', jsonb_build_array(5, 3)),
          'the audit row has the old and the new band list');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": []}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'there is at least one band');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": [1, 2, 3, 4, 5, 6, 7, 8, 9]}')$$,
                              :'sup'),
                       'RD400', 'thresholds_invalid', 'there are at most eight bands');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": [5, 5]}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a start hour is not repeated');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": [10, 5]}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'the start hours ascend');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": [24]}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a start hour is 0..23');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": [5.5]}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a start hour is whole');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": ["5"]}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a start hour is a JSON number');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_band_hours": 5}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'the bands are a list, not one number');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_min_trips": [5]}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'no other threshold takes a list');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 4, '{"norm_min_trips": 0}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a norm needs at least one trip');

select is((select row(version, changed)::text
           from trips.thresholds_set(:'sup', 4, '{"arrive_min_stay_s": 60, "arrive_stay_m": 50}', 'arrivals need a stay')),
          row(5, true)::text, 'a super turns the arrival stay on with a new version');
select is(row((trips.thresholds_active()).arrive_min_stay_s, (trips.thresholds_active()).arrive_stay_m)::text,
          row(60, 50::numeric)::text, 'and the stay is in force: 60 s within 50 m');
select is((select row(version, changed)::text from trips.thresholds_set(:'sup', 5, '{"arrive_min_stay_s": 300}')),
          row(6, true)::text, 'a stay of up to 300 s is taken');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 6, '{"arrive_min_stay_s": 301}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a stay is at most 300 s, so a pending arrival stays small');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 6, '{"arrive_min_stay_s": 30.5}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a stay is whole seconds');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 6, '{"arrive_stay_m": 151}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'the stay radius is 10 to 150 m');

select is((select row(version, changed)::text
           from trips.thresholds_set(:'sup', 6, '{"park_radius_m": 4000}', 'yard moves are not trips')),
          row(7, true)::text, 'a super turns yard moves on with a new version');
select is((trips.thresholds_active()).park_radius_m, 4000::numeric, 'and the park radius is in force: 4 km');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 7, '{"park_radius_m": 10001}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'a park radius is at most 10 km');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 7, '{"park_radius_m": -1}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'and never below 0, which is off');

select is((select row(version, changed)::text
           from trips.thresholds_set(:'sup', 7, '{"edge_m": 150}', 'a stand at the edge that turns back arrived')),
          row(8, true)::text, 'a super turns terminus edges on with a new version');
select is((trips.thresholds_active()).edge_m, 150::numeric, 'and the edge band is in force: 150 m');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 8, '{"edge_m": 301}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'an edge band is at most 300 m');
select tap.throws_hint(format($$select * from trips.thresholds_set(%L, 8, '{"edge_m": -1}')$$, :'sup'),
                       'RD400', 'thresholds_invalid', 'and never below 0, which is off');

select * from finish();
