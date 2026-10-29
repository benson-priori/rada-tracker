-- billing.refund_record: record money finance returned to the payer through the M-Pesa portal (section 5.6).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_receipt (held, unverified or active), p_amount_cents (1.. the receipt's free amount),
-- p_mpesa_reference (the portal's reference, 1..40 letters and digits, kept in upper case, once).
-- Raises: RD403 from identity.assert_staff; RD400 amount_invalid, reference_invalid; RD404 receipt_not_found; RD409
-- receipt_state (pending or reversed), refund_too_large, refund_exists, and RD403 same_approver, RD409
-- approval_state, approvers_unavailable, RD400 action_unknown from billing.movement_open.
-- Invariants: the receipt's account, then the receipt (billing.receipt_lock). The refund is written pending and its
-- amount is reserved at once in the receipt's refunded_cents, whether it applies now or waits, so
-- billing.account_settle never spends money a second staff member is deciding on, and the receipts' check refuses
-- allocations plus refunds above the amount. Money already on invoices is never refunded: a refund takes at most the
-- free amount. Under the approval rule for refund, with the receipt's tenant (none for a held receipt, its own
-- bucket), subject receipt:<id> (its receipt), payload {}. Applied at once it is applied; waiting, the approval's id is
-- returned. Returns (id, null) with the refund when applied, (null, approval_id) when waiting. Audited.
create or replace function billing.refund_record(p_actor uuid, p_receipt uuid, p_amount_cents bigint,
                                                 p_mpesa_reference text)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reference text := upper(btrim(p_mpesa_reference));
    v_row billing.receipts;
    v_refusal text;
    v_refund uuid;
    v_approval uuid;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if p_amount_cents is null or p_amount_cents not between 1 and 10000000000 then
        raise exception 'the amount is 1..10000000000 cents' using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if v_reference is null or v_reference !~ '^[A-Z0-9]{1,40}$' then
        raise exception 'the M-Pesa reference is 1..40 letters and digits' using errcode = 'RD400',
            hint = 'reference_invalid';
    end if;
    v_row := billing.receipt_lock(p_receipt, null, null);
    v_refusal := billing.receipt_refusal(v_row, 'refund', null, p_amount_cents);
    if v_refusal is not null then
        raise exception 'that refund cannot be recorded on this receipt now' using errcode = 'RD409', hint = v_refusal;
    end if;
    insert into billing.refunds as f (receipt_id, amount_cents, mpesa_reference, state, recorded_by)
    values (p_receipt, p_amount_cents, v_reference, 'pending', p_actor)
    on conflict (mpesa_reference) do nothing
    returning f.id into v_refund;
    if v_refund is null then
        raise exception 'that M-Pesa reference is already recorded' using errcode = 'RD409', hint = 'refund_exists';
    end if;
    update billing.receipts r set refunded_cents = r.refunded_cents + p_amount_cents, version = r.version + 1
    where r.id = p_receipt;
    v_approval := billing.movement_open(p_actor, 'refund', v_row.tenant_id, p_amount_cents,
                                        'receipt:' || p_receipt::text, v_refund);
    if v_approval is null then
        update billing.refunds f set state = 'applied', decided_at = now() where f.id = v_refund;
    end if;
    perform audit.record(p_actor, v_row.tenant_id, 'billing.refund_recorded',
                         jsonb_build_object('refund', v_refund, 'receipt', p_receipt, 'amount_cents', p_amount_cents,
                                            'mpesa_reference', v_reference, 'approval', v_approval));
    return query select case when v_approval is null then v_refund end, v_approval;
end $$;
