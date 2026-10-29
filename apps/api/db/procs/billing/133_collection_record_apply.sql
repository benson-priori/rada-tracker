-- billing.collection_record_apply: carry out the decision on a missed M-Pesa confirmation that staff recorded.
-- Callers: billing.approval_decide and billing.approval_withdraw only (action collection_record), holding the
-- approval.
-- Parameters: p_approval; p_approved.
-- Raises: as billing.receipt_entry_apply.
-- Invariants: approved, the receipt becomes what the receipt job would make it, for the tenant it was recorded for;
-- rejected or withdrawn, it is held (approval_rejected), and the payment row stays as evidence, so a late
-- confirmation of the same TransID is still a duplicate. Returns null, or receipt_state when the receipt is no longer
-- pending (reversed while it waited), which ends the request stale.
create or replace function billing.collection_record_apply(p_approval uuid, p_approved boolean)
returns text
language sql volatile
set search_path = pg_catalog
as $$
    select billing.receipt_entry_apply(p_approval, 'collection_record', p_approved);
$$;
