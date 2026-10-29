-- billing.receipt_entry_apply: carry out the decision on a staff entry that waited (receipt_record or
-- collection_record).
-- Callers: billing.receipt_record_apply and billing.collection_record_apply only.
-- Parameters: p_approval; p_action (the approval's action, so one action's apply never acts on another's row);
-- p_approved.
-- Raises: RD404 approval_not_found when the approval is not of that action (a dispatch bug); RD409 version_conflict
-- (billing.receipt_lock) when a reassignment raced the read, which a retry of the decision clears.
-- Invariants: billing.approval_decide holds the approval row; this takes the receipt's account, then the receipt.
-- Never raises for a business reason: an entry no longer pending returns receipt_state, and the decision
-- ends the request stale.
create or replace function billing.receipt_entry_apply(p_approval uuid, p_action text, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_receipt uuid;
begin
    select a.ref_id into v_receipt from billing.approvals a where a.id = p_approval and a.action = p_action;
    if v_receipt is null then
        raise exception 'no such approval' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    perform billing.receipt_lock(v_receipt, null, null);
    return billing.receipt_pending_decide(v_receipt, p_approved);
end $$;
