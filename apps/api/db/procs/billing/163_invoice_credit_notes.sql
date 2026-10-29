-- billing.invoice_credit_notes: the credit notes on an invoice, oldest first.
-- Callers: rada_api (members with billing_manage; staff with customers_view).
-- Parameters: p_actor, p_tenant, p_invoice.
-- Raises: RD403 from billing.assert_billing_reader; RD404 invoice_not_found, also for another tenant's invoice.
-- Invariants: read-only, on credit_notes_by_invoice. created_by is null only on the system's period_cut note.
create or replace function billing.invoice_credit_notes(p_actor uuid, p_tenant uuid, p_invoice uuid)
returns setof billing.credit_note_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
begin
    perform billing.visible_invoice(p_actor, p_tenant, p_invoice);
    return query
    select c.id, c.invoice_id, c.amount_cents, c.reason, c.created_by, c.created_at
    from billing.credit_notes c
    where c.invoice_id = p_invoice and c.tenant_id = p_tenant
    order by c.created_at, c.id;
end $$;
