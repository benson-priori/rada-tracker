-- identity.actor_kind: resolve the acting principal and refuse unknown or disabled users.
-- Callers: procedures only (identity.assert_staff, tenancy.assert_member, devices.visible_command).
-- Parameters: p_actor (identity.users.id).
-- Raises: RD403 actor_unknown, RD403 actor_disabled.
-- Invariants: a disabled user can do nothing anywhere; the first check of every actor-driven procedure.
create or replace function identity.actor_kind(p_actor uuid)
returns text
language plpgsql stable
security definer set search_path = pg_catalog, identity
as $$
declare
    v_kind text;
    v_status text;
begin
    if p_actor is null then
        raise exception 'actor required' using errcode = 'RD403', hint = 'actor_unknown';
    end if;
    select kind, status into v_kind, v_status from identity.users where id = p_actor;
    if not found then
        raise exception 'unknown actor' using errcode = 'RD403', hint = 'actor_unknown';
    end if;
    if v_status <> 'active' then
        raise exception 'actor is disabled' using errcode = 'RD403', hint = 'actor_disabled';
    end if;
    return v_kind;
end $$;
