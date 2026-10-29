-- billing.tenant_prices_list: a tenant's staff prices: per package, the override in force now and every later one,
-- cleared ones included (D3).
-- Callers: rada_api (staff with customers_view).
-- Parameters: p_actor, p_tenant.
-- Raises: RD403 from identity.assert_staff.
-- Invariants: read-only, on the primary key. in_force marks the row with the newest from_at at or before now, at most
-- one per package; a null price_cents is a cleared override. By package, then from_at. An unknown tenant has none.
create or replace function billing.tenant_prices_list(p_actor uuid, p_tenant uuid)
returns setof billing.tenant_price_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    return query
    select t.package_code, t.price_cents, t.reason, t.from_at, t.set_by, t.set_at,
           coalesce(t.from_at = f.in_force_from, false)
    from billing.tenant_prices t
    left join lateral (select max(x.from_at) as in_force_from from billing.tenant_prices x
                       where x.tenant_id = t.tenant_id and x.package_code = t.package_code
                         and x.from_at <= now()) f on true
    where t.tenant_id = p_tenant and t.from_at >= coalesce(f.in_force_from, '-infinity')
    order by t.package_code, t.from_at;
end $$;
