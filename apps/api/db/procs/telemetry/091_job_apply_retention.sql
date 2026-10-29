-- telemetry.job_apply_retention: drop telemetry older than the retention window, whole months at a time.
-- Callers: rada_worker (nightly at 03:00 Nairobi).
-- Parameters: p_keep_months (positions; default 13), p_keep_raw_months (raw packets; default 3).
-- Raises: RD400 retention_invalid when either is below 1.
-- Invariants: a partition is dropped only when its whole month is older than the cut-off (telemetry.retention_cut);
-- partitions are detached before being dropped (brief ACCESS EXCLUSIVE lock on the parent, held to commit). Device
-- events are deleted by telemetry.job_prune_device_events in its own bounded calls, so no long delete runs under
-- that lock.
-- Dynamic SQL: identifiers come from telemetry.partition_months (names matching <parent>_YYYYMM only) through
-- format('%I'); no parameter reaches an identifier.
-- dynamic-sql-reviewed-by: Benson Kimathi
create or replace function telemetry.job_apply_retention(p_keep_months integer default 13, p_keep_raw_months integer default 3)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_cut_positions date;
    v_cut_raw date;
    v_dropped integer := 0;
    r record;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if coalesce(p_keep_months, 0) < 1 or coalesce(p_keep_raw_months, 0) < 1 then
        raise exception 'retention must keep at least one month' using errcode = 'RD400', hint = 'retention_invalid';
    end if;
    v_cut_positions := telemetry.retention_cut(p_keep_months);
    v_cut_raw := telemetry.retention_cut(p_keep_raw_months);
    for r in
        select 'positions'::text as parent, m.relname, m.month
        from telemetry.partition_months('positions') m where m.month < v_cut_positions
        union all
        select 'raw_packets'::text, m.relname, m.month
        from telemetry.partition_months('raw_packets') m where m.month < v_cut_raw
        order by 3, 1
    loop
        execute format('alter table telemetry.%I detach partition telemetry.%I', r.parent, r.relname);
        execute format('drop table telemetry.%I', r.relname);
        v_dropped := v_dropped + 1;
    end loop;
    return v_dropped;
end $$;
