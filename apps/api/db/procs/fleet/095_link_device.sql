-- fleet.link_device: put a device on a vehicle from an instant onwards, with no actor or membership check.
-- Callers: procedures only (fleet.vehicle_link_device for the tenant path, install.job_activate for the
-- technician path). Both reach the same rules rather than writing fleet.vehicle_devices twice.
-- Parameters: p_tenant, p_vehicle, p_imei, p_by (the user to record as the linker, may be null for a machine
-- path), p_effective_from (defaults to now(), never in the past).
-- Raises: RD400 imei_invalid, effective_from_invalid; RD404 device_not_found; RD409 device_retired,
-- device_on_other_job, device_in_use.
-- Invariants: the device is verified here rather than by a foreign key (ADR-0027 decision 4): in inventory,
-- owned by this tenant, not retired, and not scanned on an install job still running checks (whatever its
-- tenant, read under bypass), because that job's technician reads the unit's positions until the job ends;
-- install.job_activate marks its own job live before it links. The vehicle's open link is closed at the instant
-- the new one opens, so a trip at any time resolves to one device; a link that never had duration is deleted
-- rather than closed.
-- Linking the device that is already open returns that row and writes nothing, so a retry is safe. The caller
-- owns the audit row and the event, because only it knows who asked.
create or replace function fleet.link_device(p_tenant uuid, p_vehicle uuid, p_imei text, p_by uuid,
                                             p_effective_from timestamptz default null)
returns fleet.vehicle_devices
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_from timestamptz := coalesce(p_effective_from, now());
    v_status text;
    v_owner uuid;
    v_on_job boolean;
    v_old fleet.vehicle_devices;
    v_new fleet.vehicle_devices;
begin
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    if v_from < now() - interval '1 second' then
        raise exception 'effective_from may not be in the past' using errcode = 'RD400', hint = 'effective_from_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    select d.status, d.tenant_id into v_status, v_owner from devices.devices d where d.imei = p_imei;
    v_on_job := exists (select 1 from install.jobs j where j.imei = p_imei and j.status = 'checks_running');
    perform set_config('app.bypass_rls', 'off', true);
    perform set_config('app.tenant_id', p_tenant::text, true);
    if v_status is null or v_owner is distinct from p_tenant then
        raise exception 'no such device in this fleet' using errcode = 'RD404', hint = 'device_not_found';
    end if;
    if v_status = 'retired' then
        raise exception 'the device is retired' using errcode = 'RD409', hint = 'device_retired';
    end if;
    if v_on_job then
        raise exception 'that device is being installed on a job' using errcode = 'RD409', hint = 'device_on_other_job';
    end if;
    select * into v_old from fleet.vehicle_devices d where d.vehicle_id = p_vehicle and d.effective_to is null for update;
    if v_old.id is not null and v_old.imei = p_imei then
        return v_old;
    end if;
    if exists (select 1 from fleet.vehicle_devices d
               where d.imei = p_imei and d.effective_to is null and d.vehicle_id <> p_vehicle) then
        raise exception 'that device is on another vehicle' using errcode = 'RD409', hint = 'device_in_use';
    end if;
    if v_old.id is not null then
        if v_old.effective_from >= v_from then
            delete from fleet.vehicle_devices d where d.id = v_old.id;
        else
            update fleet.vehicle_devices d set effective_to = v_from where d.id = v_old.id;
        end if;
    end if;
    insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, linked_by)
    values (p_tenant, p_vehicle, p_imei, v_from, p_by)
    returning * into v_new;
    return v_new;
end $$;
