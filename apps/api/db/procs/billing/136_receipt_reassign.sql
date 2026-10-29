-- billing.receipt_reassign: move an active receipt to the tenant whose money it really is (section 5.8).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_receipt (active), p_tenant (another tenant, with a billing account), p_reason (1..200
-- characters of plain text), p_version (the receipt's, as read).
-- Raises: RD403 from identity.assert_staff; RD400 reason_invalid; RD404 receipt_not_found, account_not_found; RD409
-- version_conflict, receipt_state (billing.receipt_refusal: not active, already that tenant's, or nothing left after
-- refunds), and RD403 same_approver, RD409 approval_state, approvers_unavailable, RD400 action_unknown from
-- billing.movement_open.
-- Invariants: both accounts in tenant_id order, then the receipt (billing.receipt_lock). The amount put to the
-- approval rule for receipt_reassign is what the receipt can still pay, for the new tenant, subject receipt:<id>,
-- payload {version, from, reason}. Applied, billing.receipt_move releases what it paid on the old tenant's invoices,
-- moves it and settles both accounts. Audited on both tenants. Returns (id, null) when applied, (null, approval_id)
-- when waiting.
create or replace function billing.receipt_reassign(p_actor uuid, p_receipt uuid, p_tenant uuid, p_reason text,
                                                    p_version integer)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_row billing.receipts;
    v_refusal text;
    v_approval uuid;
    v_meta jsonb;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if v_reason is null or not billing.text_ok(v_reason, 200) then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    if p_tenant is null then
        raise exception 'that tenant has no billing account' using errcode = 'RD404', hint = 'account_not_found';
    end if;
    v_row := billing.receipt_lock(p_receipt, p_tenant, p_version);
    v_refusal := billing.receipt_refusal(v_row, 'receipt_reassign', p_tenant, 0);
    if v_refusal is not null then
        raise exception 'that receipt cannot be reassigned now' using errcode = 'RD409', hint = v_refusal;
    end if;
    v_approval := billing.movement_open(p_actor, 'receipt_reassign', p_tenant,
                                        v_row.amount_cents - v_row.refunded_cents, 'receipt:' || p_receipt::text,
                                        p_receipt, jsonb_build_object('version', v_row.version,
                                                                      'from', v_row.tenant_id, 'reason', v_reason));
    if v_approval is null then
        perform billing.receipt_move(p_receipt, p_tenant);
    end if;
    v_meta := jsonb_build_object('receipt', p_receipt, 'from', v_row.tenant_id, 'to', p_tenant,
                                 'amount_cents', v_row.amount_cents - v_row.refunded_cents, 'reason', v_reason,
                                 'approval', v_approval);
    perform audit.record(p_actor, v_row.tenant_id, 'billing.receipt_reassigned', v_meta);
    perform audit.record(p_actor, p_tenant, 'billing.receipt_reassigned', v_meta);
    return query select case when v_approval is null then p_receipt end, v_approval;
end $$;
