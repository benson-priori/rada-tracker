-- billing.receipt_verify: ask a second person to verify, from the statement finance read, a receipt Pull failed
-- (sections 5.2 and 5.7).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_receipt (held unverified_failed), p_reason (1..200 characters of plain text naming the
-- evidence, such as the portal statement's reference), p_version (the receipt's, as read).
-- Raises: RD403 from identity.assert_staff; RD400 reason_invalid; RD404 receipt_not_found; RD409 version_conflict,
-- receipt_state (billing.receipt_verify_check: not held unverified_failed for no_line or reference, nothing left
-- after refunds, its payment reversed, a line stored since for no_line, or a reference line conflicted or naming no
-- account), and RD403 same_approver, staff_untrusted, RD409 approval_state, approvers_unavailable, RD400
-- action_unknown from billing.movement_open.
-- Invariants:
--  1. Staff never name the tenant: the money stays with the tenant it was paid to (no_line), or goes to the one the
--     statement's text names (reference); billing.receipt_verify_check decides both, and the request freezes it as
--     its tenant.
--  2. The action's floor (approval_actions.min_needed 1) makes every request wait for another trusted person,
--     whatever its rule, so it returns (null, approval_id). The amount still counts toward the requester's day sum.
--  3. The accounts in tenant_id order, then the receipt (billing.receipt_lock). The target is read once unlocked to
--     know which account to take. It rests only on what a receipt, a line and an account never change, and is
--     checked again under the lock.
--  4. Subject receipt:<id>, so nothing else moves on the receipt while the request waits; payload {version, why,
--     reason}. Audited as billing.receipt_verify_asked, never with the payer's text.
create or replace function billing.receipt_verify(p_actor uuid, p_receipt uuid, p_reason text, p_version integer)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reason text := btrim(p_reason);
    v_target uuid;
    v_row billing.receipts;
    v_check record;
    v_approval uuid;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if v_reason is null or not billing.text_ok(v_reason, 200) then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    select c.target into v_target
    from billing.receipts r
    cross join lateral billing.receipt_verify_check(r) c
    where r.id = p_receipt;
    v_row := billing.receipt_lock(p_receipt, v_target, p_version);
    select c.refusal, c.target into v_check from billing.receipt_verify_check(v_row) c;
    if v_check.refusal is not null or v_check.target is distinct from v_target then
        raise exception 'that receipt cannot be verified by staff now' using errcode = 'RD409',
            hint = coalesce(v_check.refusal, 'receipt_state');
    end if;
    v_approval := billing.movement_open(p_actor, 'receipt_verify', v_target,
                                        v_row.amount_cents - v_row.refunded_cents, 'receipt:' || p_receipt::text,
                                        p_receipt, jsonb_build_object('version', v_row.version,
                                                                      'why', v_row.unverified_why,
                                                                      'reason', v_reason));
    perform audit.record(p_actor, v_target, 'billing.receipt_verify_asked',
                         jsonb_build_object('receipt', p_receipt, 'why', v_row.unverified_why, 'from', v_row.tenant_id,
                                            'to', v_target, 'amount_cents', v_row.amount_cents - v_row.refunded_cents,
                                            'reason', v_reason, 'approval', v_approval));
    return query select null::uuid, v_approval;
end $$;
