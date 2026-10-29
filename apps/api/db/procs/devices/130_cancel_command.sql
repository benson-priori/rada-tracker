-- devices.cancel_command: queued -> cancelled, by its tenant or by staff.
-- Callers: rada_api.
-- Parameters: p_actor, p_id.
-- Raises: RD403 actor_unknown, actor_disabled; RD404 command_not_found; RD403 permission_denied.
-- Invariants: visibility and context come from devices.visible_command; only a queued command changes; returns
-- false for any other state (never raises for state); audited.
create or replace function devices.cancel_command(p_actor uuid, p_id bigint)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_cmd devices.commands%rowtype;
begin
    v_cmd := devices.visible_command(p_actor, p_id, 'commands_send', 'inventory_edit', true);
    if v_cmd.status <> 'queued' then
        return false;
    end if;
    update devices.commands set status = 'cancelled' where id = p_id;
    perform audit.record(p_actor, v_cmd.tenant_id, 'devices.command_cancelled',
        jsonb_build_object('command_id', p_id, 'imei', v_cmd.imei));
    return true;
end $$;
