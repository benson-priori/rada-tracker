-- billing.receipt_verify_check: whether staff may verify a receipt Pull failed, and whose money it then is.
-- Callers: procedures only: billing.receipt_verify before it opens its request, and billing.receipt_verify_apply under
-- its locks, so the request and the apply ask the same question of the statement as it is then.
-- Parameters: p_row (the receipt, locked by the caller, or read unlocked to know which account to lock).
-- Returns: refusal (null, or receipt_state) and target (the tenant the money goes to; null with a refusal).
-- Raises: nothing.
-- Invariants (section 5.7; security's conditions 2 and 4 and its V1):
--  1. Only a receipt held unverified_failed with money left after refunds, whose payment is still a collection.
--  2. no_line: only while the statement still has no line of its TransID. Pull never reads a held receipt again, so
--     a line stored after the hold is evidence staff never override; the receipt then leaves only by refund. The
--     money stays with the tenant it was paid to.
--  3. reference: only by its paying line, unconflicted, with the payment's paybill and amount, and only to the tenant
--     whose account that line's text names (billing.account_named, the receipt's own rule), never one staff choose.
--     A text that names no account refuses it, and the receipt stays held.
--  4. Never mismatch, conflict or not_a_payment. Reads under the caller's context (bypass).
create or replace function billing.receipt_verify_check(p_row billing.receipts, out refusal text, out target uuid)
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_pay record;
    v_line billing.statement_lines;
begin
    select p.state, p.shortcode into v_pay from payments.payments p where p.id = p_row.payment_id;
    if p_row.state is distinct from 'held' or p_row.hold_reason is distinct from 'unverified_failed'
       or p_row.amount_cents - p_row.refunded_cents <= 0 or v_pay.state is distinct from 'collection' then
        refusal := 'receipt_state';
        return;
    end if;
    select sl.* into v_line from billing.statement_lines sl where sl.trans_id = p_row.reference;
    if p_row.unverified_why = 'no_line' and v_line.trans_id is null then
        target := p_row.tenant_id;
    elsif p_row.unverified_why = 'reference' and v_line.conflict_at is null and billing.statement_pays(v_line.kind)
          and v_line.shortcode = v_pay.shortcode and v_line.amount_cents = p_row.amount_cents then
        target := billing.account_named(v_line.bill_ref);
    end if;
    if target is null then
        refusal := 'receipt_state';
    end if;
end $$;
