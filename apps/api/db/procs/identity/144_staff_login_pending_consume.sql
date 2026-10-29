-- identity.staff_login_pending_consume: consume a pending staff login (single use).
-- Callers: rada_api.
-- Parameters: p_token_hash.
-- Raises: nothing.
-- Invariants: null when unknown, expired or malformed; the row is deleted either way once seen.
create or replace function identity.staff_login_pending_consume(p_token_hash text)
returns uuid
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user uuid;
    v_expires timestamptz;
begin
    delete from identity.staff_logins_pending p where p.token_hash = p_token_hash
    returning p.user_id, p.expires_at into v_user, v_expires;
    if v_expires is null or v_expires <= now() then
        return null;
    end if;
    return v_user;
end $$;
