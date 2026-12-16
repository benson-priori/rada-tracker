-- reports.vehicle_days: each vehicle's figures per operating day, the drill-down under reports.fleet_days.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_to (the last operating day; null is today), p_days
-- (1 to 3660, counting p_to), p_after_plate (keyset: the last plate of the previous page, null for the first),
-- p_limit (vehicles per page, 1 to 200, and at most 6200 rows: p_limit times p_days).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off;
-- RD400 range_invalid, limit_invalid.
-- Invariants: the vehicles are reports.scope_vehicles, paged by plate, and each has one row per day of the range,
-- zeros on an idle day, ordered by plate then day. A page is refused over 6200 rows (200 vehicles for 31 days), one
-- vehicle always allowed, so a longer range takes fewer vehicles per page, not a bigger page. Figures and money nulls
-- as in reports.fleet_days. Read only.
create or replace function reports.vehicle_days(p_actor uuid, p_tenant uuid, p_to date default null,
                                                p_days integer default 1, p_after_plate text default null,
                                                p_limit integer default 50)
returns setof reports.vehicle_day_t
language plpgsql volatile
security definer set search_path = pg_catalog, reports
as $$
declare
    v_m tenancy.membership_t;
    v_from date;
    v_to date;
    v_money boolean;
    v_page uuid[];
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform billing.require_feature(p_tenant, 'reports');
    select r.from_day, r.to_day into v_from, v_to from reports.day_range(p_to, p_days) r;
    if p_limit is null or p_limit not between 1 and 200 then
        raise exception 'the limit is 1 to 200 vehicles' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    if p_limit > greatest(1, 6200 / p_days) then
        raise exception 'a page holds at most 6200 rows, so % vehicles over % days is too many', p_limit, p_days
            using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    v_money := payments.sees_money(v_m);
    v_page := array(select s.vehicle_id from reports.scope_vehicles(v_m, v_from, v_to) s
                    where p_after_plate is null or s.plate > p_after_plate
                    order by s.plate
                    limit p_limit);
    return query
        select f.vehicle_id, v.plate, f.day, f.trips, f.km_m, f.km_source,
               case when v_money then f.expected_cents end,
               case when v_money then f.mpesa_cents end,
               case when v_money then f.cash_cents end,
               case when v_money then reports.cents_per_km(f.mpesa_cents, f.km_m) end
        from reports.vehicle_day_figures(p_tenant, v_page, v_from, v_to) f
        join fleet.vehicles v on v.id = f.vehicle_id
        order by v.plate, f.day;
end $$;
