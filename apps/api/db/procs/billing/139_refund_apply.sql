-- billing.refund_apply: carry out the decision on a refund that waited.
-- Callers: billing.approval_decide and billing.approval_withdraw only (action refund), holding the approval.
-- Parameters: p_approval; p_approved.
-- Raises: RD404 approval_not_found when the approval is not a refund (a dispatch bug); RD409 version_conflict
-- (billing.receipt_lock) when a reassignment raced the read, which a retry of the decision clears.
-- Invariants: the receipt's account, then the receipt, then the refund, after the approval row. Approved, the refund
-- is applied; its amount was reserved when it was recorded. It re-checks under those locks that the receipt still
-- holds the money (billing.receipt_refusal with nothing more to reserve): a receipt reversed meanwhile was returned by
-- M-Pesa itself, so the refund is undone as a reject is and the request ends stale (receipt_state). A reject, a stale
-- end or a withdrawal makes the refund rejected and gives its reserve back, and an active receipt then settles its
-- account. Returns null, or the failed re-check's hint.
create or replace function billing.refund_apply(p_approval uuid, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_refund billing.refunds;
    v_row billing.receipts;
    v_refusal text;
begin
    select f.* into v_refund
    from billing.approvals a join billing.refunds f on f.id = a.ref_id
    where a.id = p_approval and a.action = 'refund';
    if v_refund.id is null then
        raise exception 'no such approval' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    v_row := billing.receipt_lock(v_refund.receipt_id, null, null);
    select f.* into v_refund from billing.refunds f where f.id = v_refund.id for update;
    if v_refund.state <> 'pending' then
        return 'receipt_state';
    end if;
    if p_approved then
        v_refusal := billing.receipt_refusal(v_row, 'refund', null, 0);
        if v_refusal is null then
            update billing.refunds f set state = 'applied', decided_at = now() where f.id = v_refund.id;
            return null;
        end if;
    end if;
    update billing.refunds f set state = 'rejected', decided_at = now() where f.id = v_refund.id;
    update billing.receipts r set refunded_cents = r.refunded_cents - v_refund.amount_cents, version = r.version + 1
    where r.id = v_refund.receipt_id;
    if v_row.state = 'active' then
        perform billing.account_settle(v_row.tenant_id);
    end if;
    return v_refusal;
end $$;
