-- fleet.vehicles_list: one page of a tenant's vehicles, with a small filter, for the fleet screen.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_filter: status, q (any part of the plate, any case,
-- spaces ignored), with_device (bool), limit (1..1000, default 200), offset (rows to skip, default 0).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 filter_invalid.
-- Invariants: a scoped member sees only plates in their scope; RLS confines the read to the tenant either way.
-- Plates are unique, so the order is total and no vehicle appears on two pages of an unchanged list.
create or replace function fleet.vehicles_list(p_actor uuid, p_tenant uuid, p_filter jsonb default '{}'::jsonb)
returns setof fleet.vehicle_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_m tenancy.membership_t;
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_limit integer;
    v_offset integer;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform fleet.vehicle_filter_check(v_f);
    v_limit := greatest(1, least(coalesce((v_f ->> 'limit')::integer, 200), 1000));
    v_offset := coalesce((v_f ->> 'offset')::integer, 0);
    return query
        select (fleet.vehicle_row(v)).*
        from fleet.vehicles_matching(v_m, p_tenant, v_f, v_limit, v_offset) v
        order by v.plate;
end $$;
