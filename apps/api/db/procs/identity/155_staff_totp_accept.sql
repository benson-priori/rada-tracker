-- identity.staff_totp_accept: store the accepted TOTP counter so a code cannot be replayed inside its window.
-- Callers: rada_api.
-- Parameters: p_user, p_counter (the RFC 6238 time step that matched).
-- Raises: RD404 user_unknown.
-- Invariants: false when p_counter is not greater than the last accepted counter (replay); the row is locked so
-- two concurrent replays cannot both pass.
create or replace function identity.staff_totp_accept(p_user uuid, p_counter bigint)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_last bigint;
begin
    select u.totp_last_counter into v_last from identity.users u where u.id = p_user and identity.holds_kind(u.id, array['staff']) for update;
    if not found then
        raise exception 'unknown staff user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_counter is null or p_counter <= v_last then
        perform identity.login_event('staff_totp', 'replay', p_user, null, null, null);
        return false;
    end if;
    update identity.users u set totp_last_counter = p_counter where u.id = p_user;
    perform identity.login_event('staff_totp', 'ok', p_user, null, null, null);
    return true;
end $$;
