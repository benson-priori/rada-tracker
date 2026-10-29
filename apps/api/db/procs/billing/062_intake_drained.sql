-- billing.intake_drained: whether Rada's own money paid before an instant has reached a tenant's account (internal).
-- Callers: billing.job_invoice_reminders, before a pause; billing.job_invariants, for pause_blocked_1h.
-- Parameters: p_tenant, p_at (the pause instant).
-- Returns false while any of these is still on its way:
--  1. a daraja_billing inbox row received before p_at that is still new or parsed;
--  2. a collection payment with trans_time before p_at and no receipt, whoever it is for, because it cannot say
--     whose it is until it has one;
--  3. a receipt of this tenant paid before p_at that is unverified or pending, which holds its own tenant only.
-- Invariants: not security definer: reads under the calling procedure's context. A fare inbox row, a held receipt and
-- anything paid at or after p_at hold nothing (section 4). Item 2 reads only collections with no receipted_at
-- (payments_to_receipt) and item 3 only receipts in flight (receipts_in_flight), so the test costs the same after
-- years of history.
create or replace function billing.intake_drained(p_tenant uuid, p_at timestamptz)
returns boolean
language sql stable
set search_path = pg_catalog
as $$
    select not exists (select 1 from payments.inbox i
                       where i.source = 'daraja_billing' and i.status in ('new', 'parsed') and i.received_at < p_at)
       and not exists (select 1 from payments.payments p
                       where p.state = 'collection' and p.receipted_at is null and p.trans_time < p_at)
       and not exists (select 1 from billing.receipts r
                       where r.tenant_id = p_tenant and r.state in ('unverified', 'pending') and r.paid_at < p_at)
$$;
