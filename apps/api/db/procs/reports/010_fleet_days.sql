-- reports.fleet_days: the fleet's figures per operating day, for "today" and "the last 7 days".
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_to (the last operating day; null is today), p_days
-- (1 to 3660, counting p_to).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, feature_off;
-- RD400 range_invalid.
-- Invariants: one row per day of the range, zeros on a day with nothing. A day's figures are the sums of
-- reports.vehicle_days over the same vehicles, so a scoped member's fleet is their plates only (E1). vehicles
-- counts the vehicles with any trip that day. km_source is odometer or gps when every vehicle-day with data agrees,
-- mixed when they differ, null when no vehicle-day has data. trip_km_m is the closed paid runs' own distance, so
-- km per trip is trip_km_m / trips while km_m also counts driving between trips. The money columns are null unless payments.sees_money
-- (Q11). Read only.
create or replace function reports.fleet_days(p_actor uuid, p_tenant uuid, p_to date default null,
                                              p_days integer default 1)
returns setof reports.fleet_day_t
language plpgsql volatile
security definer set search_path = pg_catalog, reports
as $$
declare
    v_m tenancy.membership_t;
    v_from date;
    v_to date;
    v_money boolean;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    perform billing.require_feature(p_tenant, 'reports');
    select r.from_day, r.to_day into v_from, v_to from reports.day_range(p_to, p_days) r;
    v_money := payments.sees_money(v_m);
    return query
        with f as (
            select x.* from reports.vehicle_day_figures(
                p_tenant, array(select s.vehicle_id from reports.scope_vehicles(v_m, v_from, v_to) s),
                v_from, v_to) x
        )
        select d::date,
               (count(*) filter (where f.any_trip))::integer,
               coalesce(sum(f.trips), 0)::integer,
               coalesce(sum(f.km_m), 0)::bigint,
               case when bool_or(f.km_source = 'odometer') and bool_or(f.km_source = 'gps') then 'mixed'
                    when bool_or(f.km_source = 'odometer') then 'odometer'
                    when bool_or(f.km_source = 'gps') then 'gps' end,
               case when v_money then coalesce(sum(f.expected_cents), 0)::bigint end,
               case when v_money then coalesce(sum(f.mpesa_cents), 0)::bigint end,
               case when v_money then coalesce(sum(f.cash_cents), 0)::bigint end,
               case when v_money then reports.cents_per_km(coalesce(sum(f.mpesa_cents), 0)::bigint,
                                                           coalesce(sum(f.km_m), 0)::bigint) end,
               coalesce(sum(f.trip_km_m), 0)::bigint
        from generate_series(v_from, v_to, interval '1 day') d
        left join f on f.day = d::date
        group by d
        order by d;
end $$;
