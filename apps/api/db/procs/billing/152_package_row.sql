-- billing.package_row: one package as the app and the panel show it: the terms in force now, the next terms
-- scheduled, and its features.
-- Callers: procedures only (packages_list, package_upsert).
-- Parameters: p_code.
-- Raises: nothing; null when there is no such package.
-- Invariants: the terms in force at an instant are the row with the newest from_at at or before it; the next terms are
-- the earliest row after now. Platform tables only, read under the caller's context.
create or replace function billing.package_row(p_code text)
returns billing.package_t
language sql stable
set search_path = pg_catalog
as $$
    select (p.code, p.name, p.rank, p.sort_order, p.active, t.price_cents, t.period_days, t.due_days, t.from_at,
            n.price_cents, n.period_days, n.due_days, n.from_at,
            array(select f.feature from billing.package_features f where f.package_code = p.code order by f.feature),
            p.version)::billing.package_t
    from billing.packages p
    left join lateral (select t.price_cents, t.period_days, t.due_days, t.from_at from billing.package_terms t
                       where t.package_code = p.code and t.from_at <= now()
                       order by t.from_at desc limit 1) t on true
    left join lateral (select n.price_cents, n.period_days, n.due_days, n.from_at from billing.package_terms n
                       where n.package_code = p.code and n.from_at > now()
                       order by n.from_at limit 1) n on true
    where p.code = p_code
$$;
