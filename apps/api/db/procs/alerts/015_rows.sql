-- alerts.alert_row, alerts.notification_row: project a row onto its published composite type.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the row.
-- Raises: nothing.
-- Invariants: read-only. alert_row reads the plate through the vehicle policy, so the caller's context decides what
-- it sees. notification_row leaves out the params, the dedupe key, the claim and the provider's ref: the list says
-- what happened to a message, not what it said or who is sending it. It adds what the provider last reported for it
-- (alerts.delivery_reports, by the ref), null until a report arrives.
create or replace function alerts.alert_row(p_a alerts.alerts)
returns alerts.alert_t
language sql stable
security definer set search_path = pg_catalog, alerts
as $$
    select (p_a.id, p_a.tenant_id, p_a.vehicle_id,
            (select v.plate from fleet.vehicles v where v.id = p_a.vehicle_id),
            p_a.trip_id, p_a.kind, p_a.severity, p_a.title, p_a.body, p_a.payload, p_a.status, p_a.occurrences,
            p_a.raised_at, p_a.last_seen_at, p_a.acknowledged_at, p_a.acknowledged_by, p_a.resolved_at,
            p_a.resolved_by, p_a.resolution_note)::alerts.alert_t
$$;

create or replace function alerts.notification_row(p_n alerts.notifications)
returns alerts.notification_t
language sql stable
security definer set search_path = pg_catalog, alerts
as $$
    select (p_n.id, p_n.tenant_id, p_n.alert_id, p_n.user_id, p_n.channel, p_n.template, p_n.severity, p_n.status,
            p_n.attempts, p_n.last_error, p_n.created_at, p_n.not_before, p_n.expires_at, p_n.sent_at,
            d.state, d.failure_reason, d.state_at)::alerts.notification_t
    from (values (p_n.provider, p_n.provider_ref)) k(provider, provider_ref)
    left join alerts.delivery_reports d on d.provider = k.provider and d.provider_ref = k.provider_ref
$$;
