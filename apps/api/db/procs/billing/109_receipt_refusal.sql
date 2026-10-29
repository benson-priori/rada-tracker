-- billing.receipt_refusal: why a receipt cannot take a staff action now, or null when it can.
-- Callers: procedures only: each money-in staff command before it opens its request, and its _apply under its
-- locks, so the request and the apply ask the same question.
-- Parameters: p_row (the receipt, locked by the caller); p_action (receipt_assign | receipt_reassign | refund);
-- p_tenant (the new tenant, for an assignment or a reassignment); p_amount_cents (a refund's amount beyond what is
-- already reserved: the amount at request, 0 at apply, where its reserve already counts).
-- Raises: nothing.
-- Invariants: an assignment takes a held receipt with money left, never one held unverified_failed (Pull showed it
-- false, and an active M-Pesa receipt needs a verification). A reassignment takes an active receipt with money left
-- to another tenant. A refund takes money Rada still holds and has not applied: a held, unverified or active
-- receipt, at most its free amount. Pending and reversed receipts take none of them.
create or replace function billing.receipt_refusal(p_row billing.receipts, p_action text, p_tenant uuid,
                                                   p_amount_cents bigint)
returns text
language sql immutable
set search_path = pg_catalog
as $$
    select case p_action
        when 'receipt_assign' then
            case when p_row.state <> 'held' or p_row.hold_reason = 'unverified_failed'
                      or p_row.amount_cents - p_row.refunded_cents <= 0 then 'receipt_state' end
        when 'receipt_reassign' then
            case when p_row.state <> 'active' or p_row.tenant_id = p_tenant
                      or p_row.amount_cents - p_row.refunded_cents <= 0 then 'receipt_state' end
        when 'refund' then
            case when p_row.state not in ('held', 'unverified', 'active') then 'receipt_state'
                 when p_amount_cents > p_row.amount_cents - p_row.allocated_cents - p_row.refunded_cents
                     then 'refund_too_large' end
        else 'action_unknown'
    end;
$$;
