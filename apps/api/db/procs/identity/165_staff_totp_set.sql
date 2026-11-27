-- identity.staff_totp_set: store a staff user's encrypted TOTP secret (self after step-up, or staff_manage).
-- Callers: rada_api.
-- Parameters: p_actor, p_user (a staff user), p_secret_enc (AES-GCM ciphertext, 16..256 bytes).
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD404 user_unknown; RD400 secret_invalid.
-- Invariants: resets the last accepted counter; audited. Set by someone else, it restarts the user's 72 hours
-- (identity.staff_trusted) and raises the security alert staff_trust_reset; the user's own change does neither.
create or replace function identity.staff_totp_set(p_actor uuid, p_user uuid, p_secret_enc bytea)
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
    if p_secret_enc is null or length(p_secret_enc) not between 16 and 256 then
        raise exception 'encrypted secret must be 16..256 bytes' using errcode = 'RD400', hint = 'secret_invalid';
    end if;
    update identity.users u set totp_secret_enc = p_secret_enc, totp_last_counter = -1, updated_at = now(),
        trusted_from = case when p_actor is distinct from p_user then now() else u.trusted_from end
    where u.id = p_user
    returning u.trusted_from into v_trusted;
    perform audit.record(p_actor, null, 'identity.staff_totp_set', jsonb_build_object('user_id', p_user));
    if p_actor is distinct from p_user then
        perform core.security_alert('staff_trust_reset', 'medium', p_user::text, jsonb_build_object(
            'actor', p_actor, 'user', p_user, 'what', 'totp', 'trusted_from', v_trusted));
    end if;
end $$;
