-- billing.invoice_get: one invoice of a tenant. Its lines, allocations and credit notes are the three reads beside it.
-- Callers: rada_api (members with billing_manage; staff with customers_view).
-- Parameters: p_actor, p_tenant, p_invoice.
-- Raises: RD403 from billing.assert_billing_reader; RD404 invoice_not_found, also for another tenant's invoice.
-- Invariants: read-only; the gate and the lookup are billing.visible_invoice.
create or replace function billing.invoice_get(p_actor uuid, p_tenant uuid, p_invoice uuid)
returns billing.invoice_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    return billing.visible_invoice(p_actor, p_tenant, p_invoice);
end $$;
