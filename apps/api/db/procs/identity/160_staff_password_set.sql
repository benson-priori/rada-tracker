-- identity.staff_password_set: store a staff user's Argon2 hash (self after step-up, or staff_manage).
-- Callers: rada_api.
-- Parameters: p_actor, p_user (a staff user), p_hash (the encoded Argon2 string, 20..512 chars), p_keep_session
-- (the actor's current session to keep, null to revoke every session).
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD404 user_unknown; RD400 hash_invalid.
-- Invariants: every other session of the user is revoked so a stolen session does not survive a password change;
-- audited. Set by someone else, it restarts the user's 72 hours (identity.staff_trusted) and raises the security
-- alert staff_trust_reset; the user's own change does neither.
create or replace function identity.staff_password_set(p_actor uuid, p_user uuid, p_hash text, p_keep_session uuid default null)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_trusted timestamptz;
begin
    perform identity.actor_kind(p_actor);
    if p_user is distinct from p_actor and not identity.staff_has(p_actor, 'staff_manage') then
        raise exception 'only self or staff_manage' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    if not exists (select 1 from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['staff'])) then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_hash is null or length(p_hash) not between 20 and 512 then
        raise exception 'password hash must be 20..512 chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    update identity.users u set password_hash = p_hash, updated_at = now(),
        trusted_from = case when p_actor is distinct from p_user then now() else u.trusted_from end
    where u.id = p_user
    returning u.trusted_from into v_trusted;
    perform identity.revoke_sessions_of(p_user, p_keep_session);
    perform audit.record(p_actor, null, 'identity.staff_password_set', jsonb_build_object('user_id', p_user));
    if p_actor is distinct from p_user then
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'password', 'trusted_from', v_trusted));
    end if;
end $$;
