-- identity.user_get: one user as shown to itself or to staff with customers_view.
-- Callers: rada_api.
-- Parameters: p_actor, p_user.
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied; RD404 user_unknown.
-- Invariants: roles lists every kind the user holds; never a hash, secret or counter. A read of another user writes one users.viewed audit row after the
-- read, so staff looking up a person leave a trace; a user reading itself and a refused call write none.
create or replace function identity.user_get(p_actor uuid, p_user uuid)
returns identity.user_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_u identity.users;
begin
    perform identity.actor_kind(p_actor);
    if p_user is distinct from p_actor and not identity.staff_has(p_actor, 'customers_view') then
        raise exception 'only self or customers_view' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    select * into v_u from identity.users u where u.id = p_user;
    if v_u.id is null then
        raise exception 'unknown user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_user is distinct from p_actor then
        perform audit.record(p_actor, null, 'users.viewed', jsonb_build_object('user', p_user));
    end if;
    return identity.to_user_t(v_u);
end $$;
