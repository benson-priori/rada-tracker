-- billing.receipt_row: one receipt as staff see it, with the shortcode and masked payer of its M-Pesa payment.
-- Callers: procedures only (the money-in staff reads).
-- Parameters: p_receipt.
-- Raises: nothing; null when there is no such receipt.
-- Invariants: the account text and the payer are what the payer's phone sent, so they pass through
-- core.display_text: a bidi override cannot make one account number display as another. The stored row
-- keeps the raw text. Reads under the caller's RLS context.
create or replace function billing.receipt_row(p_receipt uuid)
returns billing.receipt_t
language sql stable
set search_path = pg_catalog
as $$
    select (r.id, r.tenant_id, r.method, r.payment_id, r.reference, core.display_text(r.account_ref), r.amount_cents,
            r.allocated_cents, r.refunded_cents, r.paid_at, r.received_at, r.state, r.hold_reason, r.verified_by,
            r.verified_at, r.recorded_by, r.note, p.shortcode, core.display_text(p.payer_masked), r.version
           )::billing.receipt_t
    from billing.receipts r
    left join payments.payments p on p.id = r.payment_id
    where r.id = p_receipt;
$$;
