-- billing.receipt_take: the one place a collection payment becomes a receipt.
-- Callers: procedures only (billing.job_apply_receipts for confirmations; billing.collection_record for a staff
-- entry).
-- Parameters: p_payment (state collection); p_recorded_by (the staff member for a staff entry, else null).
-- Raises: nothing of its own; null when the payment already has a receipt or is not a collection.
-- Invariants: on conflict (payment_id) do nothing, so a second worker or a retry never makes a second receipt.
-- The reference is the TransID and paid_at the payment's own trans_time, so the day a receipt is reconciled on is
-- the day the statement shows it. A confirmation becomes what billing.receipt_classify says. A staff entry
-- starts pending, for the tenant its reference names now or none, and is decided by billing.receipt_pending_decide.
-- It settles nothing: the caller settles once the receipt is active. No exception handler.
-- The payment's receipted_at is set from its receipt in the same call, also when the receipt was already there, so
-- the receipt job never picks a payment with a receipt twice.
create or replace function billing.receipt_take(p_payment uuid, p_recorded_by uuid default null)
returns uuid
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_pending boolean := p_recorded_by is not null;
    v_id uuid;
begin
    insert into billing.receipts as r (tenant_id, method, payment_id, reference, account_ref, amount_cents, paid_at,
                                       state, hold_reason, verified_by, verified_at, recorded_by)
    select c.tenant_id, 'mpesa', p.id, p.trans_id, p.account_ref, p.amount_cents, p.trans_time,
           case when v_pending then 'pending' else c.state end,
           case when v_pending then null else c.hold_reason end,
           case when v_pending then null else c.verified_by end,
           case when not v_pending and c.verified_by is not null then now() end,
           p_recorded_by
    from payments.payments p
    cross join lateral billing.receipt_classify(p.id) c
    where p.id = p_payment
    on conflict (payment_id) do nothing
    returning r.id into v_id;
    update payments.payments p set receipted_at = r.received_at
    from billing.receipts r
    where p.id = p_payment and r.payment_id = p.id and p.receipted_at is null;
    return v_id;
end $$;
