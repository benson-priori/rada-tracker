-- identity.sessions_revoke_all: revoke every session of a user (self, or staff with staff_manage).
-- Callers: rada_api.
-- Parameters: p_actor, p_user.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied.
-- Invariants: also deletes the user's step-up grants and pending staff logins; returns the number of sessions
-- revoked by this call (0 on a retry); audited.
create or replace function identity.sessions_revoke_all(p_actor uuid, p_user uuid)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_n integer;
begin
    perform identity.actor_kind(p_actor);
    if p_user is distinct from p_actor and not identity.staff_has(p_actor, 'staff_manage') then
        raise exception 'only self or staff_manage' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    v_n := identity.revoke_sessions_of(p_user);
    perform audit.record(p_actor, null, 'identity.sessions_revoked_all', jsonb_build_object('user_id', p_user, 'count', v_n));
    return v_n;
end $$;
