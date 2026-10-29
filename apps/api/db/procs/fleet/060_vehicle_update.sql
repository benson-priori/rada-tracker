-- fleet.vehicle_update: change the describing fields of a vehicle. The plate never changes here.
-- Callers: rada_api.
-- Parameters: p_actor (member with vehicles_edit), p_tenant, p_vehicle, p_model (null keeps), p_seats (null keeps),
-- p_clear (the fields to empty, of model and seats).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found; RD400 model_invalid, seats_invalid, clear_invalid.
-- Invariants: an update names what it changes. A field left null keeps its value and a field is emptied only by
-- naming it in p_clear, so nothing is reset by omission and a wrong value can always be taken back out. A field
-- both set and cleared, or a name that is not a clearable field, is refused. A new plate is a new vehicle,
-- because trips and payments already point at this one. Audited with the old values and the new.
drop function if exists fleet.vehicle_update(uuid, uuid, uuid, text, integer);
create or replace function fleet.vehicle_update(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_model text default null,
                                                p_seats integer default null, p_clear text[] default '{}')
returns fleet.vehicle_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_old fleet.vehicles;
    v_v fleet.vehicles;
begin
    v_old := fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'vehicles_edit', true);
    if p_model is not null and length(btrim(p_model)) not between 1 and 60 then
        raise exception 'model must be 1..60 chars' using errcode = 'RD400', hint = 'model_invalid';
    end if;
    if p_seats is not null and p_seats not between 1 and 80 then
        raise exception 'seats must be 1..80' using errcode = 'RD400', hint = 'seats_invalid';
    end if;
    if p_clear is null or array_position(p_clear, null) is not null or not (p_clear <@ array['model', 'seats'])
       or ('model' = any(p_clear) and p_model is not null) or ('seats' = any(p_clear) and p_seats is not null) then
        raise exception 'clear names model or seats, and never a field that is also set'
            using errcode = 'RD400', hint = 'clear_invalid';
    end if;
    update fleet.vehicles v
    set model = case when 'model' = any(p_clear) then null else coalesce(btrim(p_model), v.model) end,
        seats = case when 'seats' = any(p_clear) then null else coalesce(p_seats, v.seats) end,
        updated_at = now()
    where v.id = p_vehicle
    returning * into v_v;
    perform audit.record(p_actor, p_tenant, 'fleet.vehicle_updated',
                         jsonb_build_object('vehicle_id', p_vehicle, 'model', v_v.model, 'seats', v_v.seats,
                                            'model_was', v_old.model, 'seats_was', v_old.seats));
    return fleet.vehicle_row(v_v);
end $$;
