-- telemetry.job_prune_device_events: delete device events older than the positions' retention window.
-- Callers: rada_worker (daily; repeated while a call returns p_limit).
-- Parameters: p_keep_months (default 13, the positions' setting); p_limit (1..100000 events per call).
-- Raises: RD400 retention_invalid when p_keep_months is below 1; RD400 limit_invalid.
-- Invariants: the cut-off is telemetry.retention_cut, as for job_apply_retention's positions (whole months, UTC),
-- so an event is kept as long as the positions around it. One call deletes at most p_limit events, so it is a short write: a long one
-- would hold the cluster-wide outbox horizon, and inside job_apply_retention it would also hold the positions
-- parent's lock taken by a partition detach.
create or replace function telemetry.job_prune_device_events(p_keep_months integer default 13,
                                                             p_limit integer default 10000)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, telemetry
as $$
declare
    v_cut timestamptz;
    v_n integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if coalesce(p_keep_months, 0) < 1 then
        raise exception 'retention must keep at least one month' using errcode = 'RD400', hint = 'retention_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    v_cut := telemetry.retention_cut(p_keep_months)::timestamp at time zone 'UTC';
    delete from telemetry.device_events e
    where e.id in (select x.id from telemetry.device_events x where x.time < v_cut limit p_limit);
    get diagnostics v_n = row_count;
    return v_n;
end $$;
