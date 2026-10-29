-- billing.receipt_record_apply: carry out the decision on a cash or bank receipt that waited.
-- Callers: billing.approval_decide and billing.approval_withdraw only (action receipt_record), holding the approval.
-- Parameters: p_approval; p_approved.
-- Raises: as billing.receipt_entry_apply.
-- Invariants: approved, the receipt is active and settles its account; rejected or withdrawn, it is held
-- (approval_rejected). Returns null, or receipt_state when the receipt is no longer pending, which ends the request
-- stale.
create or replace function billing.receipt_record_apply(p_approval uuid, p_approved boolean)
returns text
language sql volatile
set search_path = pg_catalog
as $$
    select billing.receipt_entry_apply(p_approval, 'receipt_record', p_approved);
$$;
