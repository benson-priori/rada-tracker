-- billing.receipt_verify_apply: carry out an approved staff verification of a receipt Pull failed.
-- Callers: billing.approval_decide and billing.approval_withdraw only (action receipt_verify), holding the approval.
-- Parameters: p_approval; p_approved.
-- Raises: RD404 approval_not_found when the approval is not a verification (a dispatch bug); RD409 version_conflict
-- (billing.receipt_lock) when the receipt changed tenant since the read, which a retry of the decision clears.
-- Invariants: the accounts, then the receipt, after the approval row (section 5.3's order). It re-checks under those
-- locks what the request checked, against the statement as it is now (billing.receipt_verify_check): a line stored
-- since for a no_line receipt, a conflict on a reference receipt's line, or a reversed payment refuses it, as do a
-- target other than the request's and a version other than the payload's. A failed re-check changes nothing and
-- returns its hint (receipt_state, version_conflict), and the request ends stale. A reject changes nothing, since the
-- receipt stayed held while it waited. Applied, the receipt becomes active for the request's tenant, verified_by
-- staff, keeping why Pull failed it as history, and that account settles. Audited as billing.receipt_staff_verified.
create or replace function billing.receipt_verify_apply(p_approval uuid, p_approved boolean)
returns text
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_a record;
    v_row billing.receipts;
    v_check record;
begin
    select a.ref_id, a.tenant_id, (a.payload ->> 'version')::integer as version into v_a
    from billing.approvals a where a.id = p_approval and a.action = 'receipt_verify';
    if v_a.ref_id is null then
        raise exception 'no such approval' using errcode = 'RD404', hint = 'approval_not_found';
    end if;
    if not p_approved then
        return null;
    end if;
    v_row := billing.receipt_lock(v_a.ref_id, v_a.tenant_id, null);
    select c.refusal, c.target into v_check from billing.receipt_verify_check(v_row) c;
    if v_check.refusal is not null or v_check.target is distinct from v_a.tenant_id then
        return coalesce(v_check.refusal, 'receipt_state');
    end if;
    if v_row.version is distinct from v_a.version then
        return 'version_conflict';
    end if;
    update billing.receipts r
    set tenant_id = v_a.tenant_id, state = 'active', hold_reason = null, verified_by = 'staff', verified_at = now(),
        version = r.version + 1
    where r.id = v_a.ref_id;
    perform billing.account_settle(v_a.tenant_id);
    perform audit.record(null, v_a.tenant_id, 'billing.receipt_staff_verified',
                         jsonb_build_object('receipt', v_a.ref_id, 'why', v_row.unverified_why,
                                            'from', v_row.tenant_id, 'approval', p_approval));
    return null;
end $$;
