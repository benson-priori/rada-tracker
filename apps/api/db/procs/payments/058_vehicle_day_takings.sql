-- payments.vehicle_day_takings: the money each vehicle took on each operating day of a range (internal).
-- Callers: payments.hesabu and the reports procedures, so the day's reckoning and the reports cannot drift.
-- Parameters: p_tenant, p_from, p_to (operating days, both included; the caller bounds the range).
-- Invariants: the one money rule. M-Pesa is every payment whose vehicle is known except rejected and reversed
-- ones. Matched and assigned money counts on its trip's operating day, read as the trip's taken_cents, which every
-- writer keeps equal to the sum of its matched and assigned payments under the trip's row lock (checked by
-- payments.job_invariants as trip_totals), so a read never walks the payments of every trip. Closed trips are read
-- from trips.vehicle_days, which a trigger on trips.trips keeps equal to them (checked as vehicle_day_totals), and
-- live trips from trips.trips. Pending and unmatched money counts on its own day. cash_cents is what was handed
-- over. A vehicle-day with none of these has no row. Not security definer: it reads under the calling procedure's
-- tenant context.
create or replace function payments.vehicle_day_takings(p_tenant uuid, p_from date, p_to date)
returns table(vehicle_id uuid, operating_day date, mpesa_cents bigint, cash_cents bigint)
language sql stable
set search_path = pg_catalog
as $$
    select x.vehicle_id, x.operating_day, sum(x.mpesa)::bigint, sum(x.cash)::bigint
    from (select d.vehicle_id, d.operating_day, d.taken_cents as mpesa, 0::bigint as cash
          from trips.vehicle_days d
          where d.tenant_id = p_tenant and d.operating_day between p_from and p_to and d.taken_cents > 0
          union all
          select t.vehicle_id, t.operating_day, t.taken_cents, 0
          from trips.trips t
          where t.tenant_id = p_tenant and t.status = 'live' and t.operating_day between p_from and p_to
            and t.taken_cents > 0
          union all
          select p.vehicle_id, p.operating_day, p.amount_cents, 0
          from payments.payments p
          where p.tenant_id = p_tenant and p.operating_day between p_from and p_to and p.vehicle_id is not null
            and p.state in ('pending', 'unmatched')
          union all
          select c.vehicle_id, c.operating_day, 0, c.amount_cents
          from payments.cash_handins c
          where c.tenant_id = p_tenant and c.operating_day between p_from and p_to) x
    group by x.vehicle_id, x.operating_day
$$;
