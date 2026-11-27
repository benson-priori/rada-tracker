-- identity.staff_password_only_set: let a staff user sign in by password alone, or require the TOTP step again.
-- Callers: the host's admin connection only (psql as postgres); no process role holds execute, so no endpoint can.
-- Parameters: p_actor (staff_manage), p_user (a staff user), p_on.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 user_unknown; RD409
-- password_missing (turning it on for a user with no password).
-- Invariants: audited every time; a change raises the security alert staff_trust_reset with what = password_only.
create or replace function identity.staff_password_only_set(p_actor uuid, p_user uuid, p_on boolean)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_was boolean;
    v_hash text;
begin
    perform identity.assert_staff(p_actor, 'staff_manage');
    select u.password_only, u.password_hash into v_was, v_hash
    from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['staff']) for update;
    if not found then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_on and v_hash is null then
        raise exception 'the user has no password yet' using errcode = 'RD409', hint = 'password_missing';
    end if;
    update identity.users u set password_only = p_on, updated_at = now() where u.id = p_user;
    perform audit.record(p_actor, null, 'identity.staff_password_only_set',
        jsonb_build_object('user_id', p_user, 'on', p_on, 'was', v_was));
    if p_on is distinct from v_was then
        perform core.security_alert('staff_trust_reset', case when p_on then 'high' else 'medium' end, p_user::text,
            jsonb_build_object('actor', p_actor, 'user', p_user, 'what', 'password_only', 'on', p_on, 'was', v_was));
    end if;
end $$;
