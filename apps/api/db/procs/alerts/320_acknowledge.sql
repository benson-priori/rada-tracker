-- alerts.acknowledge: a member says they have seen an open alert.
-- Callers: rada_api.
-- Parameters: p_actor (member with alerts_manage), p_tenant, p_alert.
-- Raises: RD403 from tenancy.assert_member, then feature_off; RD404 alert_not_found (what alerts.visible_alert
-- hides, money kinds included); RD409 alert_state (the alert is resolved).
-- Invariants: open -> acknowledged, under the row lock, audited. Acknowledging an acknowledged alert returns it
-- unchanged and records nothing, so a double tap is harmless.
create or replace function alerts.acknowledge(p_actor uuid, p_tenant uuid, p_alert uuid)
returns alerts.alert_t
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_a alerts.alerts;
begin
    v_a := alerts.visible_alert(p_actor, p_tenant, p_alert, 'alerts_manage', true);
    if v_a.status = 'resolved' then
        raise exception 'the alert is resolved' using errcode = 'RD409', hint = 'alert_state';
    end if;
    if v_a.status = 'open' then
        update alerts.alerts a set status = 'acknowledged', acknowledged_at = now(), acknowledged_by = p_actor
        where a.id = p_alert
        returning * into v_a;
        perform audit.record(p_actor, p_tenant, 'alerts.acknowledge', jsonb_build_object('alert_id', p_alert));
    end if;
    return alerts.alert_row(v_a);
end $$;
