-- billing.terms_for: the terms a period of a package starting on a day would freeze for a tenant (internal).
-- Callers: billing.period_terms, billing.is_upgrade.
-- Parameters: p_tenant, p_package, p_b (the period's first day; the terms are read as at its 00:00 Nairobi).
-- Returns: one row: the package (basic instead when it has no terms by then), the unit price (the tenant's newest
-- price for that package, unless it was cleared, otherwise the package's), its period and due days, the mark length
-- in force now, and the package's keys now.
-- Invariants: not security definer. Every input is keyed by an instant no later than now() when written, so a
-- period's terms never depend on when the run happens. The seed gives basic terms from the origin.
create or replace function billing.terms_for(p_tenant uuid, p_package text, p_b date)
returns table(package_code text, unit_price_cents integer, period_days integer, due_days integer, mark_days integer,
              features text[])
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_at constant timestamptz := billing.day_start(p_b);
    v_pkg text := p_package;
begin
    if not exists (select 1 from billing.package_terms t where t.package_code = v_pkg and t.from_at <= v_at) then
        v_pkg := 'basic';
    end if;
    return query
    select v_pkg,
           coalesce(o.price_cents, t.price_cents),
           t.period_days,
           t.due_days,
           s.mark_days,
           array(select f.feature from billing.package_features f where f.package_code = v_pkg order by f.feature)
    from (select pt.price_cents, pt.period_days, pt.due_days
          from billing.package_terms pt
          where pt.package_code = v_pkg and pt.from_at <= v_at
          order by pt.from_at desc
          limit 1) t
    cross join billing.settings s
    left join lateral (select tp.price_cents
                       from billing.tenant_prices tp
                       where tp.tenant_id = p_tenant and tp.package_code = v_pkg and tp.from_at <= v_at
                       order by tp.from_at desc
                       limit 1) o on true;
end $$;
