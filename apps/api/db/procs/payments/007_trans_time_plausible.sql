-- payments.trans_time_plausible: the one bound on how far a payment's own time may sit from when its body arrived.
-- Callers: procedures only (payments.job_process_inbox for fares, billing.job_apply_receipts for collections).
-- Parameters: p_time (the payment's trans_time), p_received (the inbox row's received_at).
-- Raises: nothing; false for null input.
-- Invariants: 7 days either way. A fare outside it is rejected; a collection outside it is still Rada's money and
-- is held for staff (time_out_of_bound), never applied by itself.
create or replace function payments.trans_time_plausible(p_time timestamptz, p_received timestamptz)
returns boolean
language sql immutable
set search_path = pg_catalog
as $$
    select coalesce(p_time between p_received - interval '7 days' and p_received + interval '7 days', false);
$$;
