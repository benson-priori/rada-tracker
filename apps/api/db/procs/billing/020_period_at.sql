-- billing.period_at: the decided period holding a tenant's Nairobi day of an instant (internal).
-- Callers: billing procedures, jobs and reads; the pytest through the admin fixture.
-- Parameters: p_tenant, p_at.
-- Returns: one row, or none while no decided period holds that day.
-- Invariants: not security definer: reads under the calling procedure's context. Periods run end to end, so the
-- newest one starting by that day is the only candidate. plpgsql, so its plan is kept for the session: a sql
-- function with a set clause is never inlined, and called from a FROM clause it was planned again on every call
-- (0.5 ms a call against 0.07).
create or replace function billing.period_at(p_tenant uuid, p_at timestamptz)
returns table(period_id uuid, kind text, starts_on date, ends_on date)
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_day date := billing.day_of(p_at);
begin
    return query
    select c.id, c.kind, c.starts_on, c.ends_on
    from (select p.id, p.kind, p.starts_on, p.ends_on
          from billing.periods p
          where p.tenant_id = p_tenant and p.starts_on <= v_day
          order by p.starts_on desc
          limit 1) c
    where c.ends_on > v_day;
end $$;
