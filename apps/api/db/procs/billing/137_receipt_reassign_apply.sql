-- billing.receipt_reassign_apply: carry out an approved reassignment of an active receipt.
-- Callers: billing.approval_decide and billing.approval_withdraw only (action receipt_reassign), holding the approval.
-- Parameters: p_approval; p_approved.
-- Raises: RD404 approval_not_found when the approval is not a reassignment (a dispatch bug); RD409 version_conflict
-- (billing.receipt_lock) when another change raced the read, which a retry of the decision clears.
-- Invariants: both accounts in tenant_id order, then the receipt, after the approval row. It re-checks under those
-- locks what the request checked: billing.receipt_refusal, the receipt still the payload's from tenant's, and
-- its version the payload's. A failed re-check changes nothing and returns its hint (receipt_state, version_conflict),
-- and the request ends stale. A reject changes nothing: the receipt kept paying the old tenant while it waited.
-- Otherwise null.
create or replace function billing.receipt_reassign_apply(p_approval uuid, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_a record;
    v_row billing.receipts;
    v_refusal text;
begin
    select a.ref_id, a.tenant_id, (a.payload ->> 'version')::integer as version,
           (a.payload ->> 'from')::uuid as from_tenant
    into v_a
    from billing.approvals a where a.id = p_approval and a.action = 'receipt_reassign';
    if v_a.ref_id is null then
        raise exception 'no such approval' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    if not p_approved then
        return null;
    end if;
    v_row := billing.receipt_lock(v_a.ref_id, v_a.tenant_id, null);
    v_refusal := billing.receipt_refusal(v_row, 'receipt_reassign', v_a.tenant_id, 0);
    if v_refusal is not null then
        return v_refusal;
    end if;
    if v_row.version is distinct from v_a.version or v_row.tenant_id is distinct from v_a.from_tenant then
        return 'version_conflict';
    end if;
    perform billing.receipt_move(v_a.ref_id, v_a.tenant_id);
    return null;
end $$;
