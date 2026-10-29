-- billing.receipt_move: move an active receipt to another tenant (section 5.8).
-- Callers: procedures only (billing.receipt_reassign when nobody else need approve, billing.receipt_reassign_apply).
-- Parameters: p_receipt (active, checked by billing.receipt_refusal); p_tenant.
-- Raises: nothing of its own.
-- Invariants: the caller holds both accounts, in tenant_id order, then the receipt. What the receipt paid on the old
-- tenant's invoices is released first (negative allocations, reassign), since the receipt guard refuses a tenant
-- change while anything is allocated. Then both accounts settle: the old tenant's reopened invoices take
-- its other money, and the new tenant's open invoices take this receipt. No exception handler.
create or replace function billing.receipt_move(p_receipt uuid, p_tenant uuid)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_from uuid;
begin
    select r.tenant_id into v_from from billing.receipts r where r.id = p_receipt;
    perform billing.receipt_release(p_receipt, 'reassign');
    update billing.receipts r set tenant_id = p_tenant, version = r.version + 1 where r.id = p_receipt;
    perform billing.account_settle(v_from);
    perform billing.account_settle(p_tenant);
end $$;
