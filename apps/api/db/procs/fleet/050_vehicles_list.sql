-- fleet.vehicles_list: the vehicles of a tenant, with a small filter, for the fleet screen.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_filter: status, q (plate prefix), with_device (bool),
-- limit (1..1000, default 200).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 filter_invalid.
-- Invariants: a scoped member sees only plates in their scope; RLS confines the read to the tenant either way.
create or replace function fleet.vehicles_list(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}'::jsonb)
returns setof fleet.vehicle_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_status text;
    v_q text;
    v_with_device boolean;
    v_limit integer;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if jsonb_typeof(v_f) <> 'object'
       or exists (select 1 from jsonb_object_keys(v_f) k where k not in ('status', 'q', 'with_device', 'limit'))
       or (v_f ? 'status' and jsonb_typeof(v_f -> 'status') <> 'string')
       or (v_f ? 'q' and jsonb_typeof(v_f -> 'q') <> 'string')
       or (v_f ? 'with_device' and jsonb_typeof(v_f -> 'with_device') <> 'boolean')
       or (v_f ? 'limit' and jsonb_typeof(v_f -> 'limit') <> 'number') then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    v_status := v_f ->> 'status';
    v_q := fleet.plate_norm(v_f ->> 'q');
    v_with_device := (v_f ->> 'with_device')::boolean;
    v_limit := greatest(1, least(coalesce((v_f ->> 'limit')::integer, 200), 1000));
    return query
        select (fleet.vehicle_row(v)).*
        from fleet.vehicles v
        where v.tenant_id = p_tenant
          and (v_status is null or v.status = v_status)
          and (v_q is null or v.plate like v_q || '%')
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
          and (v_with_device is null
               or v_with_device = exists (select 1 from fleet.vehicle_devices d
                                          where d.vehicle_id = v.id and d.effective_to is null))
        order by v.plate
        limit v_limit;
end $$;
