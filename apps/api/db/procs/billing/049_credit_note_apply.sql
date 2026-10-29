-- billing.credit_note_apply: carry out the end of a credit note that waited.
-- Callers: billing.approval_apply (decide and withdraw, holding the approval row).
-- Parameters: p_approval (a credit_note request); p_approved.
-- Returns: null, or credit_too_large when other credits since the request leave no room for it.
-- Raises: RD404 approval_not_found when the request is not a credit note (a dispatch bug); RD409 receipt_state from
-- billing.allocation_add.
-- Invariants: after the approval row, the tenant's account, then the invoice, then (for a surplus) its receipts.
-- Nothing was reserved at request, so a reject, a withdrawal or a failed re-check changes nothing. Approved, it writes
-- the note through billing.credit_add, by the requester, and settles the account. Not security definer; no exception
-- handler.
create or replace function billing.credit_note_apply(p_approval uuid, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_row billing.approvals;
    v_inv billing.invoices;
begin
    select a.* into v_row from billing.approvals a where a.id = p_approval and a.action = 'credit_note';
    if v_row.id is null then
        raise exception 'no such credit note request' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    if not p_approved then
        return null;
    end if;
    perform 1 from billing.accounts a where a.tenant_id = v_row.tenant_id for update;
    select i.* into v_inv from billing.invoices i where i.id = v_row.ref_id and i.tenant_id = v_row.tenant_id for update;
    if v_inv.id is null or v_row.amount_cents > v_inv.total_cents - v_inv.credited_cents then
        return 'credit_too_large';
    end if;
    perform billing.credit_add(v_inv.id, v_row.tenant_id, v_row.amount_cents, v_row.payload ->> 'reason',
                               v_row.requested_by);
    perform billing.account_settle(v_row.tenant_id);
    return null;
end $$;
