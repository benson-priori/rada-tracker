-- billing.approval_apply: carry out the end of a request through its action's own _apply.
-- Callers: billing.approval_decide and billing.approval_withdraw only, holding the approval row (internal, no grant).
-- Parameters: p_approval; p_action (the request's); p_approved (false for a reject or a withdrawal).
-- Returns: null, or the hint of the re-check the action's _apply failed under its locks.
-- Raises: whatever the action's _apply raises; CASE_NOT_FOUND for an action registered without a branch.
-- Invariants: the one dispatch. A CASE statement with no ELSE, so a new action fails closed until its branch lands, and
-- each branch is planned only when it runs. Not security definer; no exception handler.
create or replace function billing.approval_apply(p_approval uuid, p_action text, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
begin
    case p_action
        when 'receipt_record' then return billing.receipt_record_apply(p_approval, p_approved);
        when 'collection_record' then return billing.collection_record_apply(p_approval, p_approved);
        when 'receipt_assign' then return billing.receipt_assign_apply(p_approval, p_approved);
        when 'receipt_reassign' then return billing.receipt_reassign_apply(p_approval, p_approved);
        when 'receipt_verify' then return billing.receipt_verify_apply(p_approval, p_approved);
        when 'refund' then return billing.refund_apply(p_approval, p_approved);
        when 'credit_note' then return billing.credit_note_apply(p_approval, p_approved);
        when 'approval_rule' then return billing.approval_rule_apply(p_approval, p_approved);
    end case;
end $$;
