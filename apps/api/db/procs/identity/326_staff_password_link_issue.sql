-- identity.staff_password_link_issue: open a first-password link for a staff user who has no password, voiding any
-- link of theirs still open.
-- Callers: rada_api.
-- Parameters: p_actor (staff_manage), p_user (an active staff user with an email and no password), p_token_hash (hex
-- sha256 of the token, which only the email carries), p_expires_at (within the next 72 hours).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 hash_invalid, lifetime_invalid;
-- RD404 user_unknown; RD409 password_set.
-- Invariants: the user row is locked before its links, as identity.staff_password_link_redeem locks them, so two
-- issues in a race leave one open link (staff_password_links_one_open) and an issue never deadlocks a redeem; audited
-- without the hash. Returns the address the link goes to and the name it greets.
create or replace function identity.staff_password_link_issue(p_actor uuid, p_user uuid, p_token_hash text,
                                                              p_expires_at timestamptz)
returns table(email text, name text)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_email text;
    v_name text;
    v_status text;
    v_has_password boolean;
begin
    perform identity.assert_staff(p_actor, 'staff_manage');
    if not identity.hash_ok(p_token_hash) then
        raise exception 'token hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_expires_at is null or p_expires_at <= now() or p_expires_at > now() + interval '72 hours' then
        raise exception 'expiry must be within the next 72 hours' using errcode = 'RD400', hint = 'lifetime_invalid';
    end if;
    select u.email, u.name, u.status, u.password_hash is not null
    into v_email, v_name, v_status, v_has_password
    from identity.users u where u.id = p_user for update;
    if not found or v_status <> 'active' or v_email is null or not identity.holds_kind(p_user, array['staff']) then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if v_has_password then
        raise exception 'the staff user already has a password' using errcode = 'RD409', hint = 'password_set';
    end if;
    update identity.staff_password_links l set voided_at = now()
    where l.user_id = p_user and l.used_at is null and l.voided_at is null;
    insert into identity.staff_password_links(user_id, token_hash, issued_by, expires_at)
    values (p_user, p_token_hash, p_actor, p_expires_at);
    perform audit.record(p_actor, null, 'identity.staff_password_link_issued',
                         jsonb_build_object('user_id', p_user, 'expires_at', p_expires_at));
    return query select v_email, v_name;
end $$;
