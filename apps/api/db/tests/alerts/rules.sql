-- alerts.rules_get, alerts.rules_set and alerts.rules_current: the seed, the staff gate, the version check, the
-- no-op retry, every shape and range refused, the audit row, and the worker's read without an actor.
select plan(28);

select tap.mk_user('staff', 'ops') as ops \gset
select tap.mk_user('staff', 'ops') as ops_other \gset
select tap.mk_user('staff', 'finance') as finance \gset
select tap.mk_user('owner_user') as owner \gset

create function pg_temp.rules(p_tweak jsonb default '{}'::jsonb) returns jsonb
language sql as $$
    select '{"tracker_silent_minutes": 30, "tracker_parked_minutes": 180,
             "tracker_power_lost_volts": 6, "idle_factor_pct": 200, "idle_min_minutes": 30, "idle_min_samples": 10, "idle_lookback_days": 28,
             "idle_day_start": "05:00", "idle_day_end": "20:00"}'::jsonb || p_tweak
$$;
grant execute on function pg_temp.rules(jsonb) to rada_api, rada_worker;
create function pg_temp.refused(p_actor uuid, p_version integer, p_rules jsonb) returns text
language sql as $$ select format('select * from alerts.rules_set(%L, %s, %L)', p_actor, p_version, p_rules) $$;
grant execute on function pg_temp.refused(uuid, integer, jsonb) to rada_api;

set role rada_api;
select is((select row(r.version, r.tracker_silent_minutes, r.tracker_parked_minutes,
                      r.tracker_power_lost_volts, r.idle_factor_pct, r.idle_min_minutes, r.idle_min_samples, r.idle_lookback_days, r.idle_day_start,
                      r.idle_day_end, r.updated_by)::text
           from alerts.rules_get(:'ops') r),
          '(1,30,180,6,200,30,10,28,05:00:00,20:00:00,)',
          'the seed: the worker''s former windows, 6 volts and the idle defaults');
select tap.throws_hint(format('select * from alerts.rules_get(%L)', :'owner'), 'RD403', 'not_staff',
                       'a fleet owner cannot read them');
select tap.throws_hint(format('select * from alerts.rules_get(%L)', :'finance'), 'RD403', 'permission_denied',
                       'staff without platform_settings cannot read them');
select tap.throws_hint(pg_temp.refused(:'finance', 1, pg_temp.rules('{"idle_factor_pct": 300}')), 'RD403',
                       'permission_denied', 'nor change them');

select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules() - 'idle_day_end'), 'RD400', 'rules_invalid',
                       'a missing threshold is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"is_admin": true}')), 'RD400', 'rules_invalid',
                       'an unknown key is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_min_samples": "10"}')), 'RD400',
                       'rules_invalid', 'a number sent as text is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_min_samples": 10.5}')), 'RD400',
                       'rules_invalid', 'a fraction is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_lookback_days": 1e20}')), 'RD400',
                       'rules_invalid', 'a number past an integer is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_day_end": "25:00"}')), 'RD400',
                       'rules_invalid', 'a time past the day is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_day_start": 5}')), 'RD400',
                       'rules_invalid', 'a time sent as a number is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"tracker_silent_minutes": 5}')), 'RD400',
                       'rules_invalid', 'a silence under 10 minutes is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"tracker_silent_minutes": 200}')), 'RD400',
                       'rules_invalid', 'a parked window shorter than the silent one is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"tracker_power_lost_volts": 21}')), 'RD400',
                       'rules_invalid', 'a lost-power threshold over 20 volts is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_factor_pct": 99}')), 'RD400',
                       'rules_invalid', 'a factor under the usual wait is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_min_samples": 2}')), 'RD400',
                       'rules_invalid', 'fewer than 3 samples is refused');
select tap.throws_hint(pg_temp.refused(:'ops', 1, pg_temp.rules('{"idle_day_start": "20:00", "idle_day_end": "05:00"}')),
                       'RD400', 'rules_invalid', 'a day that ends before it starts is refused');
select tap.throws_hint(format('select * from alerts.rules_set(%L, 1, %L)', :'ops', '[]'), 'RD400', 'rules_invalid',
                       'a list is refused');

select is((select row(r.version, r.idle_factor_pct, r.idle_day_start, r.updated_by)::text
           from alerts.rules_set(:'ops', 1, pg_temp.rules('{"idle_factor_pct": 250, "idle_day_start": "06:30"}')) r),
          format('(2,250,06:30:00,%s)', :'ops'), 'a change bumps the version and names who made it');
select is((select r.version from alerts.rules_set(:'ops', 1, pg_temp.rules('{"idle_factor_pct": 250,
                                                                            "idle_day_start": "06:30"}')) r),
          2, 'the same values again over the old version are a retry, not a conflict');
select tap.throws_hint(pg_temp.refused(:'ops_other', 1, pg_temp.rules('{"idle_factor_pct": 300}')), 'RD409',
                       'rules_stale', 'a different change over the old version is refused');
select is((select r.version from alerts.rules_get(:'ops_other') r), 2, 'and changes nothing');
reset role;

select is((select count(*)::integer from audit.log l
           where l.what = 'alerts.rules_set' and l.actor = :'ops' and l.tenant is null
             and (l.meta ->> 'version')::integer = 2
             and (l.meta -> 'old' ->> 'idle_factor_pct')::integer = 200
             and l.meta -> 'old' ->> 'idle_day_start' = '05:00:00'
             and (l.meta -> 'new' ->> 'idle_factor_pct')::integer = 250), 1,
          'one audit row with the old and the new values, none for the retry');
select is((select s.rules_updated_by from alerts.settings s), :'ops'::uuid, 'the row records who changed it');

set role rada_worker;
select is((select row(r.version, r.idle_factor_pct, r.idle_day_start)::text from alerts.rules_current() r),
          '(2,250,06:30:00)', 'the worker reads the change on its next run, with no actor');
select throws_ok(format('select * from alerts.rules_set(%L, 2, %L)', :'ops', pg_temp.rules()), '42501', null,
                 'the worker role cannot change them');
reset role;
set role rada_api;
select throws_ok('select * from alerts.rules_current()', '42501', null,
                 'the API role reads them only through the staff gate');
reset role;
select is((select count(*)::integer from alerts.settings), 1, 'one settings row');

select * from finish();
