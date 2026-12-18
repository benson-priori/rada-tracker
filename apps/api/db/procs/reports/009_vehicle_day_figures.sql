-- reports.vehicle_day_figures: the figures of each given vehicle on each operating day of a range (internal).
-- Callers: reports.fleet_days and reports.vehicle_days.
-- Parameters: p_tenant, p_vehicles (from reports.scope_vehicles), p_from, p_to (operating days, both included).
-- Invariants: one row per vehicle and day, idle days as zeros. trips and expected_cents are the day's paid runs
-- (trips.is_paid_run), as hesabu counts them; mpesa_cents and cash_cents are payments.vehicle_day_takings. km_m is
-- the odometer's (trips.odometer_days) when the day has a row, else the sum of the day's trip distances; km_source
-- says which, null for a day with neither. trip_km_m is the distance of the day's closed paid runs alone, the
-- figure to divide by trips. any_trip counts every trip, paid or not. Closed trips are read from
-- trips.vehicle_days (kept by a trigger on trips.trips), live trips from trips.trips, so a long read is one row
-- per vehicle-day, not per trip. The rollup and the odometer days are read by their keys' tenant and day prefix and
-- narrowed to p_vehicles by the join: as an index condition behind the day range, vehicle_id = any() is one index
-- scan per vehicle. Every money figure is returned; the caller nulls what the reader may not see. Not security
-- definer: it reads under the caller's tenant context.
drop function if exists reports.vehicle_day_figures(uuid, uuid[], date, date);
create or replace function reports.vehicle_day_figures(p_tenant uuid, p_vehicles uuid[], p_from date, p_to date)
returns table(vehicle_id uuid, day date, any_trip boolean, trips integer, km_m bigint, km_source text,
              trip_km_m bigint, expected_cents bigint, mpesa_cents bigint, cash_cents bigint)
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return query
        with runs as (
            select x.vehicle_id, x.operating_day, sum(x.n)::integer as n, sum(x.expected)::bigint as expected,
                   sum(x.distance_m)::bigint as distance_m, sum(x.paid_distance_m)::bigint as paid_distance_m
            from (select d.vehicle_id, d.operating_day, d.paid_runs as n, d.expected_cents as expected, d.distance_m,
                         d.paid_distance_m
                  from trips.vehicle_days d
                  where d.tenant_id = p_tenant and d.operating_day between p_from and p_to and d.trips > 0
                  union all
                  select t.vehicle_id, t.operating_day, 0, 0, coalesce(t.distance_m, 0), 0
                  from trips.trips t
                  where t.tenant_id = p_tenant and t.status = 'live' and t.operating_day between p_from and p_to
                    and t.vehicle_id = any(p_vehicles)) x
            group by x.vehicle_id, x.operating_day
        ), takings as (
            select k.vehicle_id, k.operating_day, k.mpesa_cents, k.cash_cents
            from payments.vehicle_day_takings(p_tenant, p_from, p_to) k
            where k.vehicle_id = any(p_vehicles)
        ), odo as (
            select o.vehicle_id, o.operating_day, o.km_m
            from trips.odometer_days o
            where o.tenant_id = p_tenant and o.operating_day between p_from and p_to
        )
        select g.vehicle_id, g.day, r.vehicle_id is not null, coalesce(r.n, 0),
               coalesce(o.km_m, r.distance_m, 0),
               case when o.vehicle_id is not null then 'odometer' when r.vehicle_id is not null then 'gps' end,
               coalesce(r.paid_distance_m, 0), coalesce(r.expected, 0), coalesce(k.mpesa_cents, 0), coalesce(k.cash_cents, 0)
        from (select u.id as vehicle_id, d::date as day
              from unnest(p_vehicles) u(id)
              cross join generate_series(p_from, p_to, interval '1 day') d) g
        left join runs r on r.vehicle_id = g.vehicle_id and r.operating_day = g.day
        left join odo o on o.vehicle_id = g.vehicle_id and o.operating_day = g.day
        left join takings k on k.vehicle_id = g.vehicle_id and k.operating_day = g.day;
end $$;
