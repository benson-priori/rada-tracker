-- fleet.staff_vehicles_list: one page of every fleet's vehicles for the office, each with the name of the fleet
-- that holds it.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with vehicle_reassign), p_filter jsonb object with optional keys status (text),
-- q (any part of the plate or the fleet's name, any case, spaces ignored, up to 60 characters), limit (held to
-- 1..1000, default 200), offset (rows to skip, default 0).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: this list crosses tenants on purpose - it joins tenancy.tenants for the fleet's name - and it is the
-- one vehicle read that does, so the permission is the gate: vehicle_reassign, a super's alone, because the only
-- caller that needs a vehicle before knowing its fleet is the one about to move it. No new permission was added for
-- a read that is useless without the write. It pages in the database (the limit and offset go into
-- fleet.staff_vehicles_matching), because a list over every fleet is exactly where reading the lot to show twenty
-- rows would hurt. Plate order is total, so the page boundaries hold. Read-only: nothing is audited.
create or replace function fleet.staff_vehicles_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns table(id uuid, tenant_id uuid, tenant_name text, plate text, model text, seats integer, status text,
              current_imei text, device_since timestamptz, payment_target_kind text, payment_target_ref text,
              created_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_limit integer;
begin
    perform identity.assert_staff(p_actor, 'vehicle_reassign');
    perform fleet.staff_vehicle_filter_check(v_f);
    v_limit := greatest(1, least(coalesce((v_f ->> 'limit')::integer, 200), 1000));

    return query
        select (s.row_v).id, (s.row_v).tenant_id, s.fleet_name, (s.row_v).plate, (s.row_v).model, (s.row_v).seats,
               (s.row_v).status, (s.row_v).current_imei, (s.row_v).device_since, (s.row_v).payment_target_kind,
               (s.row_v).payment_target_ref, (s.row_v).created_at
        from (select fleet.vehicle_row(v) as row_v, t.name as fleet_name, v.plate as plate_key
              from fleet.staff_vehicles_matching(v_f, v_limit, core.page_offset(v_f)) v
              join tenancy.tenants t on t.id = v.tenant_id) s
        order by s.plate_key;
end $$;
