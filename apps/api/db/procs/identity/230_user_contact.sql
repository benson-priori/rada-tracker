-- identity.user_contact: phone, email, legacy kind, status and every held kind (roles) of a user, for notices the app sends itself.
-- Callers: rada_api.
-- Parameters: p_user.
-- Raises: nothing.
-- Invariants: zero rows when the user does not exist.
create or replace function identity.user_contact(p_user uuid)
returns table(phone text, email text, kind text, status text, roles text[])
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select u.phone, u.email, u.kind, u.status,
           array(select ur.kind from identity.user_roles ur where ur.user_id = u.id order by ur.kind)
    from identity.users u where u.id = p_user
$$;
