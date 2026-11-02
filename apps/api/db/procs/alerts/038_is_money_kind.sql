-- alerts.is_money_kind: whether an alert kind is about a vehicle's takings (internal).
-- Callers: alerts.visible_alert and alerts.list_for_tenant, which show such an alert only to a reader
-- payments.sees_money lets see money; alerts.notify_members and alerts.notification_claim_batch, which send its SMS
-- only to a member whose role holds payments_view (alerts.recipient_entitled).
-- Parameters: p_kind.
-- Invariants: the kinds alerts.job_trip_payment_alerts raises, whose title says whether fares were paid and whose
-- data carries taken_cents and expected_cents. A new kind that speaks of money is added here in the same change.
create or replace function alerts.is_money_kind(p_kind text)
returns boolean
language sql immutable
set search_path = pg_catalog
as $$
    select p_kind in ('no_payment', 'low_payment')
$$;
