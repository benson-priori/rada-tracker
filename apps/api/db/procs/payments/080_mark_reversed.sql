-- payments.mark_reversed: Safaricom reversed the transaction, so the money was never taken.
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_payment, p_reason.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 payment_not_found;
-- RD409 payment_state; RD400 reason_invalid.
-- Invariants: the payment is never deleted, because the row and its inbox body are the evidence that it once
-- existed. Its amount is subtracted from the trip it was on, so the owner's day stops counting it. The event
-- payments.reversed goes on the outbox, because an owner who was shown money yesterday must be told it is gone
-- rather than discover a number that changed by itself. Reversing twice is refused by the state check. A
-- collection payment (money to one of Rada's shortcodes) has no tenant or trip; billing.job_apply_receipts unwinds
-- its receipt, if it has one, in its own transaction.
create or replace function payments.mark_reversed(p_actor uuid, p_payment uuid, p_reason text)
returns payments.payment_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_p payments.payments;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    select * into v_p from payments.payments p where p.id = p_payment for update;
    if v_p.id is null then
        raise exception 'no such payment' using errcode = 'RD404', hint = 'payment_not_found';
    end if;
    if v_p.state not in ('pending', 'matched', 'assigned', 'unmatched', 'collection') then
        raise exception 'the payment is %', v_p.state using errcode = 'RD409', hint = 'payment_state';
    end if;
    if p_reason is null or length(btrim(p_reason)) not between 1 and 200 then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    update payments.payments p set state = 'reversed', reason = btrim(p_reason), updated_at = now()
    where p.id = p_payment;
    if v_p.trip_id is not null and v_p.state in ('matched', 'assigned') then
        update trips.trips t set taken_cents = greatest(0, coalesce(t.taken_cents, 0) - v_p.amount_cents),
                                 updated_at = now()
        where t.id = v_p.trip_id;
    end if;
    perform audit.record(p_actor, v_p.tenant_id, 'payments.reversed',
                         jsonb_build_object('payment_id', p_payment, 'trans_id', v_p.trans_id,
                                            'amount_cents', v_p.amount_cents, 'was', v_p.state,
                                            'reason', btrim(p_reason)));
    perform core.events_append('payment:' || p_payment::text, 'payments.reversed',
                               jsonb_build_object('tenant_id', v_p.tenant_id, 'payment_id', p_payment,
                                                  'vehicle_id', v_p.vehicle_id, 'trip_id', v_p.trip_id,
                                                  'amount_cents', v_p.amount_cents));
    return payments.payment_row(p_payment);
end $$;
