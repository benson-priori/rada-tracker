-- billing.receipt_assign: give a held receipt to the tenant whose money it is, after finance has checked.
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_receipt, p_tenant (with a billing account), p_version (the receipt's, as read).
-- Raises: RD403 from identity.assert_staff; RD404 receipt_not_found, account_not_found; RD409 version_conflict,
-- receipt_state (billing.receipt_refusal: not held, held unverified_failed, or nothing left after refunds), and
-- RD403 same_approver, RD409 approval_state, approvers_unavailable, RD400 action_unknown from billing.movement_open.
-- Invariants: the tenant's account, then the receipt (billing.receipt_lock). The amount put to the approval rule for
-- receipt_assign is what the receipt can still pay, for the new tenant, subject receipt:<id>, payload {version}.
-- Applied, cash, bank and a verified M-Pesa receipt become active and settle the account, and an M-Pesa receipt
-- never verified becomes unverified while verify_mpesa is on (billing.receipt_assign_to). One request per receipt
-- waits at a time, so a held receipt is never assigned and refunded at once. Returns (id, null) when applied, (null,
-- approval_id) when waiting. Audited.
create or replace function billing.receipt_assign(p_actor uuid, p_receipt uuid, p_tenant uuid, p_version integer)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_row billing.receipts;
    v_refusal text;
    v_approval uuid;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if p_tenant is null then
        raise exception 'that tenant has no billing account' using errcode = 'RD404', hint = 'account_not_found';
    end if;
    v_row := billing.receipt_lock(p_receipt, p_tenant, p_version);
    v_refusal := billing.receipt_refusal(v_row, 'receipt_assign', p_tenant, 0);
    if v_refusal is not null then
        raise exception 'that receipt cannot be assigned now' using errcode = 'RD409', hint = v_refusal;
    end if;
    v_approval := billing.movement_open(p_actor, 'receipt_assign', p_tenant, v_row.amount_cents - v_row.refunded_cents,
                                        'receipt:' || p_receipt::text, p_receipt,
                                        jsonb_build_object('version', v_row.version));
    if v_approval is null then
        perform billing.receipt_assign_to(p_receipt, p_tenant);
    end if;
    perform audit.record(p_actor, p_tenant, 'billing.receipt_assigned',
                         jsonb_build_object('receipt', p_receipt, 'hold_reason', v_row.hold_reason,
                                            'amount_cents', v_row.amount_cents - v_row.refunded_cents,
                                            'approval', v_approval));
    return query select case when v_approval is null then p_receipt end, v_approval;
end $$;
