-- identity.push_token_clear: forget the push token of the device the session is bound to, before sign-out.
-- Callers: rada_api.
-- Parameters: p_actor (the session's user), p_session (an unrevoked mobile session of the actor).
-- Raises: RD403 not_mobile_session.
-- Invariants: works on a locked device too, so a sign-out always stops its pushes; returns whether a token was
-- removed; audited when it was.
create or replace function identity.push_token_clear(p_actor uuid, p_session uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_device uuid;
begin
    select s.device_id into v_device
    from identity.sessions s
    where s.id = p_session and s.user_id = p_actor and s.kind = 'mobile' and s.revoked_at is null;
    if v_device is null then
        raise exception 'not a mobile session' using errcode = 'RD403', hint = 'not_mobile_session';
    end if;
    delete from identity.push_tokens t where t.device_id = v_device;
    if not found then
        return false;
    end if;
    perform audit.record(p_actor, null, 'identity.push_token_cleared', jsonb_build_object('device_id', v_device));
    return true;
end $$;
