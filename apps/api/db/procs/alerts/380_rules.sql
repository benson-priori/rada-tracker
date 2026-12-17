-- alerts.rules_row: the alert rules' thresholds as published (internal).
-- Callers: alerts.rules_get, alerts.rules_current, alerts.rules_set.
-- Invariants: read-only; alerts.settings has exactly one row.
drop function if exists alerts.rules_row();
create or replace function alerts.rules_row()
returns table(version integer, tracker_silent_minutes integer, tracker_parked_minutes integer,
              tracker_power_lost_volts integer, idle_factor_pct integer, idle_min_minutes integer,
              idle_min_samples integer, idle_lookback_days integer, idle_day_start time, idle_day_end time,
              updated_at timestamptz, updated_by uuid)
language sql stable
security definer set search_path = pg_catalog, alerts
as $$
    select s.rules_version, s.tracker_silent_minutes, s.tracker_parked_minutes, s.tracker_power_lost_volts,
           s.idle_factor_pct, s.idle_min_minutes, s.idle_min_samples, s.idle_lookback_days, s.idle_day_start,
           s.idle_day_end, s.rules_updated_at, s.rules_updated_by
    from alerts.settings s where s.id
$$;

-- alerts.rules_get: staff read the thresholds of the alert rules.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor.
-- Returns the one row: version, the tracker_silent windows and the voltage under which the tracker lost power, the
-- idle_at_terminus thresholds, who changed them last and when.
-- Raises: RD403 from identity.assert_staff.
-- Invariants: read-only.
drop function if exists alerts.rules_get(uuid);
create or replace function alerts.rules_get(p_actor uuid)
returns table(version integer, tracker_silent_minutes integer, tracker_parked_minutes integer,
              tracker_power_lost_volts integer, idle_factor_pct integer, idle_min_minutes integer,
              idle_min_samples integer, idle_lookback_days integer, idle_day_start time, idle_day_end time,
              updated_at timestamptz, updated_by uuid)
language plpgsql stable
security definer set search_path = pg_catalog, alerts
as $$
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    return query select * from alerts.rules_row();
end $$;

-- alerts.rules_current: the worker reads the thresholds on every run of a rule job, so a staff change takes effect
-- without a restart.
-- Callers: rada_worker. Machine path, no actor.
-- Returns the one row, as alerts.rules_get.
-- Invariants: read-only.
drop function if exists alerts.rules_current();
create or replace function alerts.rules_current()
returns table(version integer, tracker_silent_minutes integer, tracker_parked_minutes integer,
              tracker_power_lost_volts integer, idle_factor_pct integer, idle_min_minutes integer,
              idle_min_samples integer, idle_lookback_days integer, idle_day_start time, idle_day_end time,
              updated_at timestamptz, updated_by uuid)
language sql stable
security definer set search_path = pg_catalog, alerts
as $$
    select * from alerts.rules_row()
$$;

-- alerts.rules_set: staff set every threshold of the alert rules, over the version they read.
-- Callers: rada_api (staff with platform_settings, after a step-up).
-- Parameters: p_actor; p_expected_version (the version read); p_rules, an object naming exactly
-- tracker_silent_minutes, tracker_parked_minutes, tracker_power_lost_volts, idle_factor_pct, idle_min_minutes,
-- idle_min_samples, idle_lookback_days (whole numbers) and idle_day_start, idle_day_end (times, Nairobi wall-clock).
-- Returns the row in force, as alerts.rules_get.
-- Raises: RD403 from identity.assert_staff; RD400 rules_invalid (a missing, unknown or mistyped key, or a value
-- out of its range: silent 10..1440 minutes, parked from silent to 1440, power lost 1..20 volts, factor 100..1000
-- percent, floor 5..600 minutes, samples 3..1000, look-back 7..90 days, day start before day end); RD409 rules_stale
-- (another change was made over p_expected_version).
-- Invariants: the ranges are the table's checks, one source. Values equal to those in force change nothing and
-- return the row, whatever p_expected_version says, so a retry after a lost connection is not a 409. A change bumps
-- the version and is audited with the old and new values.
drop function if exists alerts.rules_set(uuid, integer, jsonb);
create or replace function alerts.rules_set(p_actor uuid, p_expected_version integer, p_rules jsonb)
returns table(version integer, tracker_silent_minutes integer, tracker_parked_minutes integer,
              tracker_power_lost_volts integer, idle_factor_pct integer, idle_min_minutes integer,
              idle_min_samples integer, idle_lookback_days integer, idle_day_start time, idle_day_end time,
              updated_at timestamptz, updated_by uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_old alerts.settings;
    v_new alerts.settings;
    c_ints constant text[] := array['tracker_silent_minutes', 'tracker_parked_minutes', 'tracker_power_lost_volts',
                                    'idle_factor_pct', 'idle_min_minutes', 'idle_min_samples',
                                    'idle_lookback_days'];
    c_times constant text[] := array['idle_day_start', 'idle_day_end'];
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_rules is null or jsonb_typeof(p_rules) <> 'object'
       or (select array_agg(k order by k) from jsonb_object_keys(p_rules) k)
          is distinct from (select array_agg(k order by k) from unnest(c_ints || c_times) k)
       or exists (select 1 from unnest(c_ints) k where jsonb_typeof(p_rules -> k) <> 'number')
       or exists (select 1 from unnest(c_times) k where jsonb_typeof(p_rules -> k) <> 'string') then
        raise exception 'name every threshold once: whole numbers and times' using errcode = 'RD400',
            hint = 'rules_invalid';
    end if;
    select * into v_old from alerts.settings s where s.id for update;
    v_new := v_old;
    begin
        v_new.tracker_silent_minutes := (p_rules ->> 'tracker_silent_minutes')::integer;
        v_new.tracker_parked_minutes := (p_rules ->> 'tracker_parked_minutes')::integer;
        v_new.tracker_power_lost_volts := (p_rules ->> 'tracker_power_lost_volts')::integer;
        v_new.idle_factor_pct := (p_rules ->> 'idle_factor_pct')::integer;
        v_new.idle_min_minutes := (p_rules ->> 'idle_min_minutes')::integer;
        v_new.idle_min_samples := (p_rules ->> 'idle_min_samples')::integer;
        v_new.idle_lookback_days := (p_rules ->> 'idle_lookback_days')::integer;
        v_new.idle_day_start := (p_rules ->> 'idle_day_start')::time;
        v_new.idle_day_end := (p_rules ->> 'idle_day_end')::time;
    exception when invalid_text_representation or invalid_datetime_format or datetime_field_overflow
                   or numeric_value_out_of_range then
        raise exception 'a threshold is not a whole number or a time' using errcode = 'RD400',
            hint = 'rules_invalid';
    end;
    if (v_new.tracker_silent_minutes, v_new.tracker_parked_minutes, v_new.tracker_power_lost_volts,
        v_new.idle_factor_pct, v_new.idle_min_minutes, v_new.idle_min_samples, v_new.idle_lookback_days,
        v_new.idle_day_start, v_new.idle_day_end)
       is not distinct from
       (v_old.tracker_silent_minutes, v_old.tracker_parked_minutes, v_old.tracker_power_lost_volts,
        v_old.idle_factor_pct, v_old.idle_min_minutes, v_old.idle_min_samples, v_old.idle_lookback_days,
        v_old.idle_day_start, v_old.idle_day_end) then
        return query select * from alerts.rules_row();
        return;
    end if;
    if p_expected_version is distinct from v_old.rules_version then
        raise exception 'the rules changed since they were read' using errcode = 'RD409', hint = 'rules_stale';
    end if;
    begin
        update alerts.settings s
        set tracker_silent_minutes = v_new.tracker_silent_minutes,
            tracker_parked_minutes = v_new.tracker_parked_minutes,
            tracker_power_lost_volts = v_new.tracker_power_lost_volts,
            idle_factor_pct = v_new.idle_factor_pct,
            idle_min_minutes = v_new.idle_min_minutes,
            idle_min_samples = v_new.idle_min_samples,
            idle_lookback_days = v_new.idle_lookback_days,
            idle_day_start = v_new.idle_day_start,
            idle_day_end = v_new.idle_day_end,
            rules_version = s.rules_version + 1,
            rules_updated_at = now(),
            rules_updated_by = p_actor
        where s.id;
    exception when check_violation then
        raise exception 'a threshold is out of its range' using errcode = 'RD400', hint = 'rules_invalid';
    end;
    perform audit.record(p_actor, null, 'alerts.rules_set', jsonb_build_object(
        'version', v_old.rules_version + 1,
        'old', jsonb_build_object(
            'tracker_silent_minutes', v_old.tracker_silent_minutes,
            'tracker_parked_minutes', v_old.tracker_parked_minutes,
            'tracker_power_lost_volts', v_old.tracker_power_lost_volts,
            'idle_factor_pct', v_old.idle_factor_pct, 'idle_min_minutes', v_old.idle_min_minutes,
            'idle_min_samples', v_old.idle_min_samples, 'idle_lookback_days', v_old.idle_lookback_days,
            'idle_day_start', v_old.idle_day_start, 'idle_day_end', v_old.idle_day_end),
        'new', p_rules));
    return query select * from alerts.rules_row();
end $$;
