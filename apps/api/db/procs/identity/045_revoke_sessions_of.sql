-- identity.revoke_sessions_of: revoke every live session of a user (optionally keeping one), delete their step-up
-- grants and the user's pending staff logins.
-- Callers: procedures only (sessions_revoke_all, user_set_status, staff_password_set, pin_device_lockout,
-- tenancy.member_remove).
-- Parameters: p_user, p_except (a session id to keep, null for none).
-- Raises: nothing of its own.
-- Invariants: a revoked session never comes back; returns the number of sessions revoked by this call.
create or replace function identity.revoke_sessions_of(p_user uuid, p_except uuid default null)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_n integer;
begin
    with r as (
        update identity.sessions set revoked_at = now()
        where user_id = p_user and revoked_at is null and (p_except is null or id <> p_except)
        returning id
    ), g as (
        delete from identity.stepup_grants where session_id in (select id from r)
    )
    select count(*) into v_n from r;
    delete from identity.staff_logins_pending where user_id = p_user;
    return v_n;
end $$;
