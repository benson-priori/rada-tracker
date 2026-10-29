-- payments.payment_row: project a payment onto payments.payment_t, with the plate the money belongs to.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the payment id.
-- Raises: nothing (a null composite when the payment is not visible).
-- Invariants: read-only. A payment that resolved to no vehicle has no plate, which is exactly how the staff
-- screen for unmatched money should show it.
create or replace function payments.payment_row(p_payment uuid)
returns payments.payment_t
language sql stable
security definer set search_path = pg_catalog, payments
as $$
    select (p.id, p.tenant_id, p.trans_id, p.source, p.amount_cents, p.trans_time, p.operating_day, p.shortcode,
            p.account_ref, p.payer_masked, p.vehicle_id, v.plate, p.trip_id, p.state, p.reason,
            p.created_at)::payments.payment_t
    from payments.payments p
    left join fleet.vehicles v on v.id = p.vehicle_id
    where p.id = p_payment
$$;
