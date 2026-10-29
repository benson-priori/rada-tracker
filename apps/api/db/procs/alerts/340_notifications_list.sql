-- alerts.notifications_list: what was sent, parked, failed or expired, so an owner who heard nothing can see why.
-- Callers: rada_api.
-- Parameters: p_actor (member with alerts_manage), p_tenant, p_since (created at or after), p_limit (1..500),
-- p_before (the last id of the previous page).
-- Raises: RD403 from tenancy.assert_member; RD400 limit_invalid.
-- Invariants: newest first by id, cut in the database. A member with a vehicle scope sees only their own
-- notifications, because another member's may be about plates outside the scope. Params, the dedupe key and the
-- destination are never returned.
create or replace function alerts.notifications_list(p_actor uuid, p_tenant uuid, p_since timestamptz default null,
                                                     p_limit integer default 100, p_before bigint default null)
returns setof alerts.notification_t
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_m tenancy.membership_t;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'alerts_manage');
    if p_limit is null or p_limit not between 1 and 500 then
        raise exception 'limit is 1 to 500' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
        select r.*
        from alerts.notifications n
        cross join lateral alerts.notification_row(n) r
        where n.tenant_id = p_tenant
          and (v_m.vehicle_scope is null or n.user_id = p_actor)
          and (p_since is null or n.created_at >= p_since)
          and (p_before is null or n.id < p_before)
        order by n.id desc
        limit p_limit;
end $$;
