-- alerts.alert_get: one alert.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_alert.
-- Raises: RD403 from tenancy.assert_member, then feature_off; RD404 alert_not_found (unknown, another tenant's,
-- outside the scope, or a money kind the reader may not see).
-- Invariants: read-only; visibility is alerts.visible_alert's.
create or replace function alerts.alert_get(p_actor uuid, p_tenant uuid, p_alert uuid)
returns alerts.alert_t
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    return alerts.alert_row(alerts.visible_alert(p_actor, p_tenant, p_alert, 'fleet_view'));
end $$;
