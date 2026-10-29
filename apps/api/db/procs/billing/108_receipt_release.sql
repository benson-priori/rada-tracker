-- billing.receipt_release: take back everything an active receipt has paid on invoices, newest invoice first.
-- Callers: procedures only (the reversal in billing.job_apply_receipts; billing.receipt_move for a reassignment).
-- Parameters: p_receipt (active); p_reason (reversal | reassign).
-- Raises: RD409 receipt_state (billing.allocation_add) when the receipt is not active.
-- Invariants: one negative allocation per invoice it still pays, for that invoice's net, through
-- billing.allocation_add, so each invoice's paid_cents and status and the receipt's allocated_cents move with the row
-- and nothing is released twice. The caller holds the receipt's account and then the receipt. The invoices are taken
-- here after the receipt, which cannot deadlock: every path to a tenant's invoices and receipts holds its account
-- first. Afterwards allocated_cents is 0, which a change of tenant or state needs. No exception handler.
create or replace function billing.receipt_release(p_receipt uuid, p_reason text)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_inv record;
begin
    for v_inv in
        select a.invoice_id, a.tenant_id, sum(a.amount_cents)::bigint as net
        from billing.allocations a
        where a.receipt_id = p_receipt
        group by a.invoice_id, a.tenant_id
        having sum(a.amount_cents) > 0
        order by max(a.id) desc
    loop
        perform billing.allocation_add(p_receipt, v_inv.invoice_id, v_inv.tenant_id, -v_inv.net, p_reason);
    end loop;
end $$;
