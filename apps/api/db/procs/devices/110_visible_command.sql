-- devices.visible_command: load a command the actor may see, establishing the matching RLS context.
-- Callers: procedures only (devices.cancel_command, devices.get_command).
-- Parameters: p_actor, p_id, p_tenant_perm (permission a member needs), p_staff_perm (permission staff need),
-- p_lock (select for update).
-- Raises: RD403 actor_unknown, actor_disabled; RD404 command_not_found (no row, a tenant the actor is not an
-- active member of, or a stock-device command for a non-staff actor); RD403 permission_denied (member or staff
-- without the permission), not_staff never (staff kind is derived from the user row).
-- Invariants: a non-member learns nothing about a command's existence; the context it leaves (bypass for staff,
-- tenant for members) is the calling procedure's context for the rest of the transaction.
create or replace function devices.visible_command(p_actor uuid, p_id bigint, p_tenant_perm text, p_staff_perm text,
                                                   p_lock boolean)
returns devices.commands
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_kind text;
    v_cmd devices.commands%rowtype;
    v_hint text;
begin
    v_kind := identity.actor_kind(p_actor);
    perform set_config('app.bypass_rls', 'on', true);
    if p_lock then
        select * into v_cmd from devices.commands where id = p_id for update;
    else
        select * into v_cmd from devices.commands where id = p_id;
    end if;
    if not found then
        raise exception 'command not found' using errcode = 'RD404', hint = 'command_not_found';
    end if;
    if v_kind = 'staff' then
        perform identity.assert_staff(p_actor, p_staff_perm);
        return v_cmd;
    end if;
    if v_cmd.tenant_id is null then
        raise exception 'command not found' using errcode = 'RD404', hint = 'command_not_found';
    end if;
    begin
        perform tenancy.assert_member(p_actor, v_cmd.tenant_id, p_tenant_perm);
    exception when sqlstate 'RD403' then
        get stacked diagnostics v_hint = pg_exception_hint;
        if v_hint = 'permission_denied' then
            raise;
        end if;
        raise exception 'command not found' using errcode = 'RD404', hint = 'command_not_found';
    end;
    return v_cmd;
end $$;
