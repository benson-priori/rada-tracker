-- billing.receipt_record: record cash or a bank transfer that finance received for a tenant (section 5.4).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_tenant (with a billing account), p_method (cash | bank), p_reference (the slip or transfer
-- reference, 1..60 characters of plain text, compared in upper case, once per method), p_amount_cents
-- (1..10,000,000,000), p_paid_on (the Nairobi day it was received: not in the future, at most 366 days ago), p_note (up
-- to 200 characters of plain text, or null).
-- Raises: RD403 from identity.assert_staff; RD400 method_invalid, reference_invalid, amount_invalid, day_invalid,
-- note_invalid, and action_unknown from billing.movement_open; RD404 account_not_found; RD409 receipt_exists, and
-- approval_state, approvers_unavailable from billing.movement_open.
-- Invariants: the account row is taken first (5.3). The receipt is written pending and put to the approval rule for
-- receipt_record, subject receipt:<id>, payload {}. At or below the requester's day bound for that tenant it becomes
-- active at once and settles the account; above it, it waits for another staff member. Returns (id, null) when
-- applied, (null, approval_id) when waiting. Never takes M-Pesa money: a missed confirmation is
-- billing.collection_record, or a late confirmation would credit the owner twice. Audited.
create or replace function billing.receipt_record(p_actor uuid, p_tenant uuid, p_method text, p_reference text,
                                                  p_amount_cents bigint, p_paid_on date, p_note text)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_reference text := upper(btrim(p_reference));
    v_note text := nullif(btrim(p_note), '');
    v_today date;
    v_receipt uuid;
    v_approval uuid;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    v_today := billing.day_of(now());
    if p_method is null or p_method not in ('cash', 'bank') then
        raise exception 'the method is cash or bank' using errcode = 'RD400', hint = 'method_invalid';
    end if;
    if v_reference is null or not billing.text_ok(v_reference, 60) then
        raise exception 'a reference is 1..60 characters of plain text' using errcode = 'RD400',
            hint = 'reference_invalid';
    end if;
    if p_amount_cents is null or p_amount_cents not between 1 and 10000000000 then
        raise exception 'the amount is 1..10000000000 cents' using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if p_paid_on is null or p_paid_on > v_today or p_paid_on < v_today - 366 then
        raise exception 'the day is today or up to 366 days ago' using errcode = 'RD400', hint = 'day_invalid';
    end if;
    if v_note is not null and not billing.text_ok(v_note, 200) then
        raise exception 'a note is up to 200 characters of plain text' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    if p_tenant is null then
        raise exception 'that tenant has no billing account' using errcode = 'RD404', hint = 'account_not_found';
    end if;
    perform billing.accounts_lock(array[p_tenant]);
    insert into billing.receipts as r (tenant_id, method, reference, amount_cents, paid_at, state, recorded_by, note)
    values (p_tenant, p_method, v_reference, p_amount_cents, billing.day_start(p_paid_on), 'pending', p_actor, v_note)
    on conflict (method, reference) do nothing
    returning r.id into v_receipt;
    if v_receipt is null then
        raise exception 'that % reference is already recorded', p_method using errcode = 'RD409',
            hint = 'receipt_exists';
    end if;
    v_approval := billing.movement_open(p_actor, 'receipt_record', p_tenant, p_amount_cents,
                                        'receipt:' || v_receipt::text, v_receipt);
    if v_approval is null then
        perform billing.receipt_pending_decide(v_receipt, true);
    end if;
    perform audit.record(p_actor, p_tenant, 'billing.receipt_recorded',
                         jsonb_build_object('receipt', v_receipt, 'method', p_method, 'reference', v_reference,
                                            'amount_cents', p_amount_cents, 'paid_on', p_paid_on,
                                            'approval', v_approval));
    return query select case when v_approval is null then v_receipt end, v_approval;
end $$;
