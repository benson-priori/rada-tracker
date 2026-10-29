-- identity.session_revoke: revoke one session of the actor, or any session for staff with staff_manage.
-- Callers: rada_api.
-- Parameters: p_actor, p_session.
-- Raises: RD403 actor_unknown, actor_disabled.
-- Invariants: false for an unknown, foreign or already revoked session (indistinguishable to the caller); a
-- revoked session loses its step-up grant; audited.
create or replace function identity.session_revoke(p_actor uuid, p_session uuid)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user uuid;
    v_revoked timestamptz;
begin
    perform identity.actor_kind(p_actor);
    select s.user_id, s.revoked_at into v_user, v_revoked from identity.sessions s where s.id = p_session for update;
    if v_user is null or v_revoked is not null then
        return false;
    end if;
    if v_user <> p_actor and not identity.staff_has(p_actor, 'staff_manage') then
        return false;
    end if;
    update identity.sessions s set revoked_at = now() where s.id = p_session;
    delete from identity.stepup_grants g where g.session_id = p_session;
    perform audit.record(p_actor, null, 'identity.session_revoked', jsonb_build_object('session_id', p_session, 'user_id', v_user));
    return true;
end $$;
