-- billing.allocation_add: move money between a receipt and an invoice, the one place their counters move (internal).
-- Callers: billing.account_settle (settle), billing.credit_note_apply (credit_release), billing.receipt_release
-- (reversal, reassign).
-- Parameters: p_receipt, p_invoice, p_tenant (the invoice's), p_amount_cents (positive applies, negative releases),
-- p_reason.
-- Raises: RD409 receipt_state unless the invoice is p_tenant's and the receipt is active and of p_tenant. An overdraw
-- on either side is refused by their checks (23514).
-- Invariants: not security definer; no lock and no exception handler. The caller holds the account, the invoice and
-- the receipt, and the rows are written in that order too. The allocation row, the invoice's paid_cents and status,
-- and the receipt's allocated_cents move in one call, so they never disagree.
create or replace function billing.allocation_add(p_receipt uuid, p_invoice uuid, p_tenant uuid, p_amount_cents bigint,
                                                  p_reason text)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
begin
    update billing.invoices i
    set paid_cents = i.paid_cents + p_amount_cents,
        status = case when i.credited_cents + i.paid_cents + p_amount_cents = i.total_cents then 'paid' else 'open' end
    where i.id = p_invoice and i.tenant_id = p_tenant;
    if not found then
        raise exception 'money moves only to an invoice of the receipt''s tenant'
            using errcode = 'RD409', hint = 'receipt_state';
    end if;
    update billing.receipts r
    set allocated_cents = r.allocated_cents + p_amount_cents
    where r.id = p_receipt and r.state = 'active' and r.tenant_id = p_tenant;
    if not found then
        raise exception 'money moves only from an active receipt of the invoice''s tenant'
            using errcode = 'RD409', hint = 'receipt_state';
    end if;
    insert into billing.allocations(receipt_id, invoice_id, tenant_id, amount_cents, reason)
    values (p_receipt, p_invoice, p_tenant, p_amount_cents, p_reason);
end $$;
