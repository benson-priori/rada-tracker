-- fleet.zone_routes_list: the learned routes of a set, for a map layer.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_zone_set (null means the current published set).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: the rows are fleet.zone_routes_json's, the engine's own view, in its order (origin, destination, id),
-- with checkpoints in driving order and [] for a route without any. RLS confines the read to the tenant, so a set id
-- from another tenant returns nothing rather than another tenant's routes.
create or replace function fleet.zone_routes_list(p_actor uuid, p_tenant uuid, p_zone_set uuid default null)
returns table(id uuid, origin_zone uuid, destination_zone uuid, checkpoints jsonb)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
declare
    v_id uuid := p_zone_set;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if v_id is null then
        select s.id into v_id from fleet.zone_sets s
        where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    end if;
    return query
        select r.id, r.origin, r.destination, coalesce(r.checkpoints, '[]'::jsonb)
        from rows from (jsonb_to_recordset(fleet.zone_routes_json(v_id))
                 as (id uuid, origin uuid, destination uuid, checkpoints jsonb)) with ordinality
             r(id, origin, destination, checkpoints, n)
        order by r.n;
end $$;
