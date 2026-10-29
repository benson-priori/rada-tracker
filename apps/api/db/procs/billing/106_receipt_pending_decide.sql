-- billing.receipt_pending_decide: end the wait of a staff entry. Approved, it becomes what it would have been
-- without a wait; otherwise it is kept as evidence, held (approval_rejected).
-- Callers: procedures only (billing.receipt_record and billing.collection_record when nobody else need approve, and
-- billing.receipt_entry_apply for their approvals).
-- Parameters: p_receipt; p_approved.
-- Raises: nothing of its own. Returns receipt_state, changing nothing, when the receipt is no longer pending (an
-- M-Pesa entry reversed while it waited); otherwise null.
-- Invariants: the caller holds the receipt's account, then the receipt. Cash and bank become active. An M-Pesa entry
-- keeps the tenant it was recorded for: when billing.receipt_classify still names that tenant it is unverified (or
-- active while verify_mpesa is off), otherwise it is held for classify's reason, reference_invalid at the least. So
-- an account opened since can never receive money the approver saw going to nobody. An active receipt settles its
-- account. No exception handler.
create or replace function billing.receipt_pending_decide(p_receipt uuid, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_row billing.receipts;
    v_tenant uuid;
    v_state text;
    v_hold text;
    v_verified text;
begin
    select * into v_row from billing.receipts r where r.id = p_receipt;
    if v_row.state is distinct from 'pending' then
        return 'receipt_state';
    end if;
    if not p_approved then
        v_state := 'held';
        v_hold := 'approval_rejected';
    elsif v_row.method <> 'mpesa' then
        v_state := 'active';
    else
        select c.tenant_id, c.state, c.hold_reason, c.verified_by into v_tenant, v_state, v_hold, v_verified
        from billing.receipt_classify(v_row.payment_id) c;
        if v_row.tenant_id is null or v_tenant is distinct from v_row.tenant_id then
            v_state := 'held';
            v_hold := coalesce(v_hold, 'reference_invalid');
            v_verified := null;
        end if;
    end if;
    update billing.receipts r
    set state = v_state, hold_reason = v_hold, verified_by = v_verified,
        verified_at = case when v_verified is not null then now() end, version = r.version + 1
    where r.id = p_receipt;
    if v_state = 'active' then
        perform billing.account_settle(v_row.tenant_id);
    end if;
    return null;
end $$;
