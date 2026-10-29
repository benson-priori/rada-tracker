-- devices.enqueue_identify: queue the one fixed command an installer needs, so a technician can confirm the
-- unit in their hand is the unit that answers.
-- Callers: procedures only (install.job_identify). Not granted to any role: the tenant and staff paths go
-- through devices.enqueue_command, which carries the verb allowlist and the actor's permission.
-- Parameters: p_imei, p_by (the user to record, a technician who is not a member of the device's tenant).
-- Raises: RD404 device_unknown; RD409 device_retired.
-- Invariants: the command text is the literal getinfo, so there is no text to validate and no verb to check
-- against the tenant allowlist. The command inherits the device's tenant, like every other command. An already
-- queued install identify for the same device by the same user is returned rather than duplicated, because the
-- technician's phone will retry on one bar of signal; one another user left queued is not, since
-- install.job_identify_get shows a technician only their own.
create or replace function devices.enqueue_identify(p_imei text, p_by uuid)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_status text;
    v_tenant uuid;
    v_id bigint;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select d.status, d.tenant_id into v_status, v_tenant from devices.devices d where d.imei = p_imei;
    if v_status is null then
        raise exception 'unknown device' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_status = 'retired' then
        raise exception 'the device is retired' using errcode = 'RD409', hint = 'device_retired';
    end if;
    select c.id into v_id from devices.commands c
    where c.imei = p_imei and c.source = 'install' and c.command = 'getinfo' and c.status = 'queued'
      and c.actor = p_by
    order by c.id desc limit 1;
    if v_id is not null then
        return v_id;
    end if;
    insert into devices.commands(imei, tenant_id, command, source, actor)
    values (p_imei, v_tenant, 'getinfo', 'install', p_by)
    returning id into v_id;
    return v_id;
end $$;
