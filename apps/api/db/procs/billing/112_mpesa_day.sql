-- billing.mpesa_day: Rada's side of one Nairobi day of M-Pesa money, by TransID (section 5.9).
-- Callers: procedures only (billing.mpesa_receipts_for_day lists it, billing.reconciliation_record counts it), so the
-- read and the record always agree.
-- Parameters: p_day (a Nairobi calendar date, 00:00 to 24:00, because the paybill statement cuts at midnight).
-- Raises: nothing.
-- Invariants: every M-Pesa receipt whose paid_at (its payment's trans_time) falls on the day, whatever its state, a
-- reversed one included, since the statement shows the money arriving; and every collection payment of that day the
-- receipt job has not taken yet (no receipted_at), with no receipt fields, so a confirmation is never missing from
-- the comparison. Both sides compare the day's instants, never day_of of a column: under forced RLS a qual with a
-- non-leakproof function is never an index condition. The receipts come from receipts_mpesa_paid, the payments from
-- payments_to_receipt, so payments never depends on billing. The account text and the payer pass through
-- core.display_text.
-- Reads under the caller's RLS context.
create or replace function billing.mpesa_day(p_day date)
returns setof billing.mpesa_day_t
language sql stable
set search_path = pg_catalog
as $$
    select (p.trans_id, p.amount_cents::bigint, p.trans_time, p.shortcode, r.id, r.state, r.hold_reason, r.tenant_id,
            core.display_text(p.account_ref), core.display_text(p.payer_masked))::billing.mpesa_day_t
    from billing.receipts r
    join payments.payments p on p.id = r.payment_id
    where r.method = 'mpesa' and r.paid_at >= billing.day_start(p_day) and r.paid_at < billing.day_start(p_day + 1)
    union all
    select (p.trans_id, p.amount_cents::bigint, p.trans_time, p.shortcode, null, null, null, null,
            core.display_text(p.account_ref), core.display_text(p.payer_masked))::billing.mpesa_day_t
    from payments.payments p
    where p.state = 'collection' and p.receipted_at is null and p.trans_time >= billing.day_start(p_day)
      and p.trans_time < billing.day_start(p_day + 1);
$$;
