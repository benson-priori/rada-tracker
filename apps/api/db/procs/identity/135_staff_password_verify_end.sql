-- identity.staff_password_verify_end: record the result of a staff password check and apply the lockout rule
-- (10 failures in 15 minutes lock the account for 15 minutes).
-- Callers: rada_api.
-- Parameters: p_user, p_ok, p_ip, p_user_agent.
-- Raises: RD404 user_unknown.
-- Invariants: failures are the wrong login events after the last success and inside the window, so a success
-- clears the count. The cutoff is the id of that success, not its timestamp, because several attempts inside one
-- transaction share now(); returns the active lock end or null.
create or replace function identity.staff_password_verify_end(p_user uuid, p_ok boolean, p_ip text, p_user_agent text)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_locked timestamptz;
    v_failures bigint;
begin
    select u.staff_locked_until into v_locked from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['staff']) for update;
    if not found then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_ok then
        perform identity.login_event('staff_password', 'ok', p_user, null, p_ip, p_user_agent);
    else
        perform identity.login_event('staff_password', 'wrong', p_user, null, p_ip, p_user_agent);
        select count(*) into v_failures
        from identity.login_events e
        where e.user_id = p_user and e.kind = 'staff_password' and e.outcome = 'wrong'
          and e.at >= now() - interval '15 minutes'
          and e.id > coalesce((select max(o.id) from identity.login_events o
                               where o.user_id = p_user and o.kind = 'staff_password' and o.outcome = 'ok'), 0);
        if v_failures >= 10 then
            v_locked := now() + interval '15 minutes';
            update identity.users u set staff_locked_until = v_locked where u.id = p_user;
            perform core.security_alert('staff_lockout', 'medium', p_user::text, jsonb_build_object('ip', p_ip));
        end if;
    end if;
    return case when v_locked > now() then v_locked end;
end $$;
