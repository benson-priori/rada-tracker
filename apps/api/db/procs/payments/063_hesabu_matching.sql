-- payments.hesabu_matching: the day's reckoning for the vehicles a search reaches, in plate order, so the list and its
-- count cannot disagree (internal).
-- Callers: payments.hesabu and payments.hesabu_count, after their member and package checks.
-- Parameters: p_tenant, p_day, p_scope (the member's vehicle scope, null means every vehicle), p_q (from
-- core.search_term; any part of the plate), p_limit and p_offset, null and 0 for every vehicle. They are applied here,
-- not by the caller, because the pinned search_path stops the planner inlining this function.
-- Raises: nothing.
-- Invariants: one query, and it never guesses. expected_cents is the sum of the published medians for the trips of the
-- day, counting zero for a trip whose route has no published median, so a quiet cell lowers the expectation rather
-- than inventing one. trips are the day's paid runs (trips.is_paid_run). mpesa_cents and cash_cents are
-- payments.vehicle_day_takings, the rule the reports share: money that reached the vehicle's till is the vehicle's
-- whether or not a trip was found for it, so a dead tracker cannot take a day's fares off the number, and a trip that
-- crosses 03:00 keeps its fares on the day its trip and expectation are. variance is mpesa plus cash minus expected, so
-- a negative number is money missing against expectation, which is the only question this screen exists to answer. A
-- vehicle is listed when it is active now or has a figure that day (a paid run, M-Pesa or a hand-in), so selling or
-- retiring a vehicle never changes a past day's reckoning. The id settles a plate two vehicles have shared, so the
-- order is total and no row appears on two pages. plpgsql, not SQL, because trips.is_paid_run is created after this
-- schema's procedures.
create or replace function payments.hesabu_matching(p_tenant uuid, p_day date, p_scope text[], p_q text,
                                                    p_limit integer default null, p_offset integer default 0)
returns table(vehicle_id uuid, plate text, trips integer, expected_cents bigint, mpesa_cents bigint,
              cash_cents bigint, variance_cents bigint)
language plpgsql stable
set search_path = pg_catalog
as $$
begin
    return query
        with vehicles as (
            select v.id, v.plate, v.status from fleet.vehicles v
            where v.tenant_id = p_tenant
              and (p_scope is null or v.plate = any(p_scope))
              and (p_q is null or strpos(replace(v.plate, ' ', ''), p_q) > 0)
        ), day_trips as (
            select t.vehicle_id, count(*)::integer as n, coalesce(sum(t.expected_cents), 0)::bigint as expected
            from trips.trips t
            where t.tenant_id = p_tenant and t.operating_day = p_day and trips.is_paid_run(t.close_reason)
            group by t.vehicle_id
        ), day_takings as (
            select k.vehicle_id, k.mpesa_cents, k.cash_cents
            from payments.vehicle_day_takings(p_tenant, p_day, p_day) k
        )
        select v.id, v.plate, coalesce(dt.n, 0), coalesce(dt.expected, 0), coalesce(dk.mpesa_cents, 0),
               coalesce(dk.cash_cents, 0),
               coalesce(dk.mpesa_cents, 0) + coalesce(dk.cash_cents, 0) - coalesce(dt.expected, 0)
        from vehicles v
        left join day_trips dt on dt.vehicle_id = v.id
        left join day_takings dk on dk.vehicle_id = v.id
        where v.status = 'active' or dt.vehicle_id is not null or dk.vehicle_id is not null
        order by v.plate, v.id
        limit p_limit offset p_offset;
end $$;
