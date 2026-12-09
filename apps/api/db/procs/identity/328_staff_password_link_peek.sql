-- identity.staff_password_link_peek: whom an open first-password link is for, so the page can name the account
-- before the password is chosen.
-- Callers: rada_api.
-- Parameters: p_token_hash (hex sha256 of the token in the link).
-- Raises: RD404 link_invalid for every refusal alike: no such link, used, voided, expired, or a user who is no longer
-- an active staff user without a password.
-- Invariants: reads only; touches no tenant table.
create or replace function identity.staff_password_link_peek(p_token_hash text)
returns table(user_id uuid, email text, name text, expires_at timestamptz)
language plpgsql stable
security definer set search_path = pg_catalog, identity
as $$
begin
    return query
    select u.id, u.email, u.name, l.expires_at
    from identity.staff_password_links l
    join identity.users u on u.id = l.user_id
    where l.token_hash = p_token_hash and l.used_at is null and l.voided_at is null and l.expires_at > now()
      and u.status = 'active' and u.password_hash is null and u.email is not null
      and identity.holds_kind(u.id, array['staff']);
    if not found then
        raise exception 'the link is not open' using errcode = 'RD404', hint = 'link_invalid';
    end if;
end $$;
