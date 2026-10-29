-- install.job_record_check: record one field check of an install.
-- Callers: rada_api.
-- Parameters: p_actor (the job's technician), p_job, p_kind (power | ignition | gps | sim | tamper | mounting),
-- p_result (pass | fail), p_value (a small jsonb object with what was measured).
-- Raises: RD403 actor_unknown, actor_disabled; RD404 job_not_found; RD409 job_state, check_not_begun,
-- check_unproven; RD400 check_kind_invalid, check_result_invalid, check_value_invalid.
-- Invariants: one row per kind per job, so recording the same check again replaces it rather than appending; a
-- retried request on a bad connection therefore leaves one row, and a technician who fixes a fault and
-- re-measures ends with the passing result. A pass of power, ignition, gps or sim is stored only when its window
-- was begun (install.job_check_begin) and telemetry since then proves it (install.check_evidence), so no code path
-- can assert a pass without data; a fail needs neither. Audited.
create or replace function install.job_record_check(p_actor uuid, p_job uuid, p_kind text, p_result text,
                                                    p_value jsonb default '{}'::jsonb)
returns install.job_check_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_j install.jobs;
    v_c install.job_checks;
    v_why text;
begin
    v_j := install.visible_job(p_actor, p_job, true, true);
    if v_j.status <> 'checks_running' then
        raise exception 'the job is %', v_j.status using errcode = 'RD409', hint = 'job_state';
    end if;
    if p_kind is null or p_kind not in ('power', 'ignition', 'gps', 'sim', 'tamper', 'mounting') then
        raise exception 'unknown check kind' using errcode = 'RD400', hint = 'check_kind_invalid';
    end if;
    if p_result is null or p_result not in ('pass', 'fail') then
        raise exception 'result must be pass or fail' using errcode = 'RD400', hint = 'check_result_invalid';
    end if;
    if jsonb_typeof(coalesce(p_value, '{}'::jsonb)) <> 'object' or length(coalesce(p_value, '{}'::jsonb)::text) > 2000 then
        raise exception 'value must be a small json object' using errcode = 'RD400', hint = 'check_value_invalid';
    end if;
    if p_result = 'pass' and p_kind in ('power', 'ignition', 'gps', 'sim') then
        v_why := install.check_evidence(p_job, p_kind);
        if v_why = 'not_begun' then
            raise exception 'begin the % check first', p_kind using errcode = 'RD409', hint = 'check_not_begun';
        elsif v_why <> 'proven' then
            raise exception 'telemetry does not prove the % check: %', p_kind, v_why
                using errcode = 'RD409', hint = 'check_unproven';
        end if;
    end if;
    insert into install.job_checks(tenant_id, job_id, kind, result, value, by_user)
    values (v_j.tenant_id, p_job, p_kind, p_result, coalesce(p_value, '{}'::jsonb), p_actor)
    on conflict (job_id, kind) do update
        set result = excluded.result, value = excluded.value, at = now(), by_user = excluded.by_user
    returning * into v_c;
    perform audit.record(p_actor, v_j.tenant_id, 'install.job_check_recorded',
                         jsonb_build_object('job_id', p_job, 'kind', p_kind, 'result', p_result));
    return (v_c.id, v_c.job_id, v_c.kind, v_c.result, v_c.value, v_c.at, v_c.by_user)::install.job_check_t;
end $$;
