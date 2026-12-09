-- identity.staff_password_link_redeem: set a staff user's first password from an open link, spending the link.
-- Callers: rada_api.
-- Parameters: p_token_hash (hex sha256 of the token in the link), p_hash (the encoded Argon2 string, 20..512 chars).
-- Raises: RD400 hash_invalid; RD404 link_invalid, for every refusal alike, as identity.staff_password_link_peek.
-- Invariants: locks the user row, then the link row, as identity.staff_password_link_issue does, and checks both again
-- under the locks, so a link sets a password once even when redeemed twice at once, and never over a password set
-- meanwhile. The user's own act, so it neither restarts identity.staff_trusted nor raises staff_trust_reset. Every
-- session of the user is revoked; audited as the user. Returns the user.
create or replace function identity.staff_password_link_redeem(p_token_hash text, p_hash text)
returns uuid
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user uuid;
    v_link uuid;
begin
    if p_hash is null or length(p_hash) not between 20 and 512 then
        raise exception 'password hash must be 20..512 chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    select l.user_id into v_user from identity.staff_password_links l where l.token_hash = p_token_hash;
    if found then
        perform 1 from identity.users u
        where u.id = v_user and u.status = 'active' and u.password_hash is null and u.email is not null
          and identity.holds_kind(u.id, array['staff'])
        for update;
        if found then
            select l.id into v_link from identity.staff_password_links l
            where l.token_hash = p_token_hash and l.used_at is null and l.voided_at is null and l.expires_at > now()
            for update;
        end if;
    end if;
    if v_link is null then
        raise exception 'the link is not open' using errcode = 'RD404', hint = 'link_invalid';
    end if;
    update identity.users u set password_hash = p_hash, updated_at = now() where u.id = v_user;
    update identity.staff_password_links l set used_at = now() where l.id = v_link;
    perform identity.revoke_sessions_of(v_user, null);
    perform audit.record(v_user, null, 'identity.staff_password_link_redeemed', jsonb_build_object('user_id', v_user));
    return v_user;
end $$;
