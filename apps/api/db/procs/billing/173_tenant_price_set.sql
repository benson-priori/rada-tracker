-- billing.tenant_price_set: staff set one tenant's own price on one package from an instant, or clear it (Q10, D3).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_tenant, p_package, p_price_cents (0..10000000; null clears the override, so the package's
-- terms price applies again from p_from_at), p_reason (1..200 characters, no control or bidi characters), p_from_at
-- (null means now; never earlier than now).
-- Raises: RD403 from identity.assert_staff; RD400 from_invalid, amount_invalid, reason_invalid; RD404
-- tenant_not_found, package_not_found; RD409 from_taken (another price for that package starts at that instant).
-- Invariants:
--  1. Prices are appended, never changed, and a period reads the one in force at its own start, so a running period
--     and every issued invoice keep theirs. No owner path takes a price (B1).
--  2. Retry-safe: the same price at the same instant again changes nothing.
--  3. Audited with the reason. Returns the from_at used.
create or replace function billing.tenant_price_set(p_actor uuid, p_tenant uuid, p_package text,
                                                    p_price_cents integer, p_reason text,
                                                    p_from_at timestamptz default null)
returns timestamptz
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_from timestamptz := coalesce(p_from_at, now());
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if v_from < now() then
        raise exception 'a price starts now or later' using errcode = 'RD400', hint = 'from_invalid';
    end if;
    if p_price_cents not between 0 and 10000000 then
        raise exception 'the price is 0..10000000 cents, or null to clear'
            using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if not coalesce(billing.text_ok(p_reason, 200), false) then
        raise exception 'a reason is 1 to 200 characters' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    if not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'unknown tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if not exists (select 1 from billing.packages p where p.code = p_package) then
        raise exception 'no package %', p_package using errcode = 'RD404', hint = 'package_not_found';
    end if;

    insert into billing.tenant_prices(tenant_id, package_code, from_at, price_cents, reason, set_by)
    values (p_tenant, p_package, v_from, p_price_cents, p_reason, p_actor)
    on conflict (tenant_id, package_code, from_at) do nothing;
    if not found then
        if exists (select 1 from billing.tenant_prices t
                   where t.tenant_id = p_tenant and t.package_code = p_package and t.from_at = v_from
                     and t.price_cents is not distinct from p_price_cents and t.reason = p_reason) then
            return v_from;
        end if;
        raise exception 'another price for % starts at that instant', p_package
            using errcode = 'RD409', hint = 'from_taken';
    end if;

    perform audit.record(p_actor, p_tenant, 'billing.tenant_price_set', jsonb_build_object(
        'package', p_package, 'from_at', v_from, 'price_cents', p_price_cents, 'reason', p_reason));
    return v_from;
end $$;
