-- identity.stepup_grant: record that a session passed a second factor until p_until.
-- Callers: rada_api (after the app verified the step-up method).
-- Parameters: p_session, p_until.
-- Raises: RD404 session_unknown (not a live session), RD400 lifetime_invalid.
-- Invariants: one grant per session, bound to it (deleted with the session's revocation); a repeat upserts.
create or replace function identity.stepup_grant(p_session uuid, p_until timestamptz)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    if p_until is null or p_until <= now() then
        raise exception 'grant end must be in the future' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    if not exists (select 1 from identity.sessions s
                   where s.id = p_session and s.revoked_at is null and now() <= s.absolute_expires_at) then
        raise exception 'session is not live' using errcode = 'RD404', hint = 'session_unknown';
    end if;
    insert into identity.stepup_grants(session_id, until) values (p_session, p_until)
    on conflict (session_id) do update set until = excluded.until, created_at = now();
end $$;
