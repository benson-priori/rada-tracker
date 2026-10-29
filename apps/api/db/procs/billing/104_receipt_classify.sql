-- billing.receipt_classify: what a collection payment becomes as a receipt (section 5.2).
-- Callers: procedures only (billing.receipt_take; billing.receipt_pending_decide for a staff entry decided later).
-- Parameters: p_payment (a payments.payments row in state collection).
-- Raises: nothing; no row when the payment is not a collection.
-- Invariants, in order:
--  1. The door (wrong_door): the billing confirmation URL (daraja_billing), or a staff entry (manual with no inbox
--     row, from billing.collection_record). Money to Rada's number through any other door, the fare URL or the SMS
--     path, is held for staff.
--  2. The time (time_out_of_bound): payments.trans_time_plausible against when the body arrived, or when staff
--     recorded it. Held, never rejected, because the money is in Rada's paybill.
--  3. The reference (reference_invalid): the account text names an account by billing.account_named's rule, the one
--     the staff verification of a statement line uses too.
--  4. Otherwise it is that account's tenant's: unverified while billing.settings.verify_mpesa is on (or unread),
--     active with verified_by off when it is off.
create or replace function billing.receipt_classify(p_payment uuid)
returns table(tenant_id uuid, state text, hold_reason text, verified_by text)
language plpgsql stable
set search_path = pg_catalog
as $$
declare
    v_pay record;
    v_tenant uuid;
begin
    select p.source, p.inbox_id, p.trans_time, p.created_at, p.account_ref, i.received_at
    into v_pay
    from payments.payments p
    left join payments.inbox i on i.id = p.inbox_id
    where p.id = p_payment and p.state = 'collection';
    if not found then
        return;
    end if;
    if not (v_pay.source = 'daraja_billing' or (v_pay.source = 'manual' and v_pay.inbox_id is null)) then
        return query select null::uuid, 'held'::text, 'wrong_door'::text, null::text;
        return;
    end if;
    if not payments.trans_time_plausible(v_pay.trans_time, coalesce(v_pay.received_at, v_pay.created_at)) then
        return query select null::uuid, 'held'::text, 'time_out_of_bound'::text, null::text;
        return;
    end if;
    v_tenant := billing.account_named(v_pay.account_ref);
    if v_tenant is null then
        return query select null::uuid, 'held'::text, 'reference_invalid'::text, null::text;
    elsif coalesce((select s.verify_mpesa from billing.settings s), true) then
        return query select v_tenant, 'unverified'::text, null::text, null::text;
    else
        return query select v_tenant, 'active'::text, null::text, 'off'::text;
    end if;
end $$;
