-- billing.invoice_allocations: the money applied to an invoice and released from it, in the order it moved.
-- Callers: rada_api (members with billing_manage; staff with customers_view).
-- Parameters: p_actor, p_tenant, p_invoice.
-- Raises: RD403 from billing.assert_billing_reader; RD404 invoice_not_found, also for another tenant's invoice.
-- Invariants: read-only, on allocations_by_invoice. A negative amount releases an earlier allocation.
create or replace function billing.invoice_allocations(p_actor uuid, p_tenant uuid, p_invoice uuid)
returns setof billing.allocation_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform billing.visible_invoice(p_actor, p_tenant, p_invoice);
    return query
    select a.id, a.receipt_id, a.invoice_id, a.amount_cents, a.reason, a.created_at
    from billing.allocations a
    where a.invoice_id = p_invoice and a.tenant_id = p_tenant
    order by a.id;
end $$;
