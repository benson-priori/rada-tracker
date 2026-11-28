-- fleet.vehicle_reassign: a staff super moves a vehicle from one fleet to another, with everything that says
-- "where this vehicle is now" and nothing that says "what it did".
-- Callers: rada_api (staff; the route also asserts the step-up).
-- Parameters: p_actor (staff with vehicle_reassign), p_vehicle, p_to_tenant (an active fleet), p_reason (1..200
-- characters, kept on the audit row).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied, tenant_inactive;
-- RD404 tenant_not_found, vehicle_not_found; RD400 reason_invalid, same_tenant; RD409 trip_live.
-- Invariants: the current state moves in one transaction - the vehicle, the open fleet.vehicle_devices row, the
-- tracker, telemetry.latest, the learned night spots and trips.engine_states, without which the worker would write
-- the next trip under the old fleet. Of the tracker only tenant_id moves: the move changes who owns the tracker,
-- never what it is doing, so a unit left tamper or offline keeps that status (unlike devices.assign_to_fleet, where
-- stock -> assigned is a real change of state). Its queued and sent commands are cancelled, because a command the
-- old fleet asked for must never be answered, or answered under its name, once the vehicle has left: the new owner
-- sends its own. Every historical row keeps its own tenant_id and is left untouched, so the old fleet's
-- reports, invoices and takings still answer for the days it served the vehicle. The open payment target is closed
-- as of now rather than moved, because a till and a package belong to a fleet; a target that had not started yet is
-- dropped, as fleet.vehicle_set_status drops it. A live trip blocks the move (the unique index
-- trips_one_live_per_vehicle), because a trip that started in one fleet may not end in another: close it first.
-- The destination fleet is share-locked so a suspension cannot land halfway, and the vehicle and its tracker are
-- row-locked so a concurrent link or allocation cannot cross the move. Audited as fleet.vehicle_reassigned against
-- the destination fleet and announced on the vehicle's outbox stream.
create or replace function fleet.vehicle_reassign(p_actor uuid, p_vehicle uuid, p_to_tenant uuid, p_reason text)
returns fleet.vehicle_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_reason text := btrim(coalesce(p_reason, ''));
    v_status text;
    v_v fleet.vehicles;
    v_imei text;
    v_cancelled integer := 0;
begin
    perform identity.assert_staff(p_actor, 'vehicle_reassign');
    if char_length(v_reason) < 1 or char_length(v_reason) > 200 then
        raise exception 'a reason of 1..200 characters is required'
            using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select t.status into v_status from tenancy.tenants t where t.id = p_to_tenant for share;
    if not found then
        raise exception 'unknown fleet' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if v_status <> 'active' then
        raise exception 'the fleet is %', v_status using errcode = 'RD403', hint = 'tenant_inactive';
    end if;
    select * into v_v from fleet.vehicles v where v.id = p_vehicle for update;
    if not found then
        raise exception 'unknown vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    if v_v.tenant_id = p_to_tenant then
        raise exception 'the vehicle is already in that fleet' using errcode = 'RD400', hint = 'same_tenant';
    end if;
    if exists (select 1 from trips.trips t where t.vehicle_id = p_vehicle and t.status = 'live') then
        raise exception 'the vehicle is on a live trip' using errcode = 'RD409', hint = 'trip_live';
    end if;

    select d.imei into v_imei
    from fleet.vehicle_devices d where d.vehicle_id = p_vehicle and d.effective_to is null;
    if v_imei is not null then
        perform 1 from devices.devices d where d.imei = v_imei for update;
        update devices.devices d set tenant_id = p_to_tenant, updated_at = now() where d.imei = v_imei;
        update fleet.vehicle_devices d set tenant_id = p_to_tenant
        where d.vehicle_id = p_vehicle and d.effective_to is null;
        update telemetry.latest l set tenant_id = p_to_tenant where l.imei = v_imei;
        update devices.commands c set status = 'cancelled'
        where c.imei = v_imei and c.status in ('queued', 'sent');
        get diagnostics v_cancelled = row_count;
    end if;
    update fleet.vehicles v set tenant_id = p_to_tenant, updated_at = now() where v.id = p_vehicle;
    update trips.engine_states e set tenant_id = p_to_tenant where e.vehicle_id = p_vehicle;
    update fleet.auto_night_spots n set tenant_id = p_to_tenant where n.vehicle_id = p_vehicle;
    update fleet.vehicle_payment_targets t set effective_to = now()
    where t.vehicle_id = p_vehicle and t.effective_to is null and t.effective_from < now();
    delete from fleet.vehicle_payment_targets t where t.vehicle_id = p_vehicle and t.effective_to is null;

    perform audit.record(p_actor, p_to_tenant, 'fleet.vehicle_reassigned',
                         jsonb_build_object('vehicle_id', p_vehicle, 'from_tenant', v_v.tenant_id,
                                            'to_tenant', p_to_tenant, 'plate', v_v.plate, 'imei', v_imei,
                                            'commands_cancelled', v_cancelled, 'reason', v_reason));
    perform core.events_append('vehicle:' || p_vehicle::text, 'fleet.vehicle_reassigned',
                               jsonb_build_object('tenant_id', p_to_tenant, 'vehicle_id', p_vehicle,
                                                  'from_tenant', v_v.tenant_id, 'to_tenant', p_to_tenant,
                                                  'plate', v_v.plate, 'imei', v_imei));
    select * into v_v from fleet.vehicles v where v.id = p_vehicle;
    return fleet.vehicle_row(v_v);
end $$;
