-- billing.collection_record: record M-Pesa money that reached one of Rada's shortcodes but whose confirmation never
-- arrived, from the paybill statement (section 5.10).
-- Callers: rada_api (staff with customer_billing_edit).
-- Parameters: p_actor, p_shortcode (listed and in force at p_trans_time), p_trans_id (the M-Pesa TransID, 1..40
-- letters and digits, kept in upper case), p_amount_cents (1..2,147,483,647, the column's range: the statement is
-- the bound, a second person checks it above the day bound, and Pull compares it exactly), p_trans_time (not
-- in the future), p_account_ref (the account text as the statement shows it, up to 40 characters of plain text, or
-- null), p_reason (1..200 characters of plain text).
-- Raises: RD403 from identity.assert_staff; RD400 trans_id_invalid, amount_invalid, time_invalid, reference_invalid,
-- reason_invalid, and action_unknown from billing.movement_open; RD409 shortcode_unlisted, receipt_exists, and
-- approval_state, approvers_unavailable from billing.movement_open.
-- Invariants:
--  1. It writes the payments.payments row itself (manual, state collection, no inbox row, the reason kept), so a late
--     confirmation of the same TransID is a duplicate in payments.job_process_inbox and never a second credit; a
--     TransID already known is refused. Never billing.receipt_record, which is a separate ledger.
--  2. The receipt is made in the same transaction, pending, by billing.receipt_take, so the receipt job never makes a
--     second one. Its tenant is the one its account text names now, or none, after the account row is taken.
--  3. It goes to the approval rule for collection_record with that tenant (none is its own bucket), subject
--     receipt:<id>, payload {}. At or below the day bound it is decided at once, as the receipt job would decide it
--     (unverified while verify_mpesa is on); above it, it waits for another staff member, so a second person checks
--     the statement before Rada believes it.
-- Returns (id, null) with the receipt when decided, (null, approval_id) when waiting. Audited.
create or replace function billing.collection_record(p_actor uuid, p_shortcode text, p_trans_id text,
                                                     p_amount_cents bigint, p_trans_time timestamptz,
                                                     p_account_ref text, p_reason text)
returns table(id uuid, approval_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_trans_id text := upper(btrim(p_trans_id));
    v_ref text := nullif(btrim(p_account_ref), '');
    v_reason text := btrim(p_reason);
    v_payment uuid;
    v_tenant uuid;
    v_receipt uuid;
    v_approval uuid;
begin
    perform identity.assert_staff(p_actor, 'customer_billing_edit');
    if v_trans_id is null or v_trans_id !~ '^[A-Z0-9]{1,40}$' then
        raise exception 'a TransID is 1..40 letters and digits' using errcode = 'RD400', hint = 'trans_id_invalid';
    end if;
    if p_amount_cents is null or p_amount_cents not between 1 and 2147483647 then
        raise exception 'the amount is 1..2147483647 cents' using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if p_trans_time is null or p_trans_time > now() then
        raise exception 'the time is not in the future' using errcode = 'RD400', hint = 'time_invalid';
    end if;
    if v_ref is not null and not billing.text_ok(v_ref, 40) then
        raise exception 'the account text is up to 40 characters of plain text' using errcode = 'RD400',
            hint = 'reference_invalid';
    end if;
    if v_reason is null or not billing.text_ok(v_reason, 200) then
        raise exception 'a reason is 1..200 characters of plain text' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    if not exists (select 1 from core.collection_shortcodes c
                   where c.shortcode = p_shortcode and (c.retired_at is null or p_trans_time < c.retired_at)) then
        raise exception 'that shortcode is not one of Rada''s at that time' using errcode = 'RD409',
            hint = 'shortcode_unlisted';
    end if;
    insert into payments.payments as p (tenant_id, trans_id, source, amount_cents, trans_time, operating_day,
                                        shortcode, account_ref, state, reason)
    values (null, v_trans_id, 'manual', p_amount_cents, p_trans_time, core.operating_day(p_trans_time), p_shortcode,
            v_ref, 'collection', v_reason)
    on conflict (trans_id) do nothing
    returning p.id into v_payment;
    if v_payment is null then
        raise exception 'that TransID is already recorded' using errcode = 'RD409', hint = 'receipt_exists';
    end if;
    select c.tenant_id into v_tenant from billing.receipt_classify(v_payment) c;
    perform billing.accounts_lock(array[v_tenant]);
    v_receipt := billing.receipt_take(v_payment, p_actor);
    v_approval := billing.movement_open(p_actor, 'collection_record', v_tenant, p_amount_cents,
                                        'receipt:' || v_receipt::text, v_receipt);
    if v_approval is null then
        perform billing.receipt_pending_decide(v_receipt, true);
    end if;
    perform audit.record(p_actor, v_tenant, 'billing.collection_recorded',
                         jsonb_build_object('receipt', v_receipt, 'payment', v_payment, 'trans_id', v_trans_id,
                                            'shortcode', p_shortcode, 'amount_cents', p_amount_cents,
                                            'reason', v_reason, 'approval', v_approval));
    return query select case when v_approval is null then v_receipt end, v_approval;
end $$;
