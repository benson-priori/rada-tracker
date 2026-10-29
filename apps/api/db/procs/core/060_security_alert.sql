-- core.security_alert: record a detection or abuse signal as an outbox event and an audit row.
-- Callers: rada_api, rada_worker, procedures (session_refresh, pin_device_lockout).
-- Parameters: p_rule ([a-z0-9_]{1,60}), p_severity (low | medium | high | critical), p_subject (what the alert
-- is about, up to 200 chars), p_payload (jsonb details, never a secret).
-- Raises: RD400 rule_invalid, severity_invalid.
-- Invariants: event type security.alert on aggregate security:<rule>; the audit row has actor null; returns the
-- event id.
create or replace function core.security_alert(p_rule text, p_severity text, p_subject text, p_payload jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_payload jsonb;
    v_id bigint;
begin
    if p_rule is null or p_rule !~ '^[a-z0-9_]{1,60}$' then
        raise exception 'rule must be 1..60 chars of [a-z0-9_]' using errcode = 'RD400', hint = 'rule_invalid';
    end if;
    if p_severity not in ('low', 'medium', 'high', 'critical') then
        raise exception 'severity must be low, medium, high or critical' using errcode = 'RD400', hint = 'severity_invalid';
    end if;
    v_payload := coalesce(p_payload, '{}'::jsonb)
                 || jsonb_build_object('rule', p_rule, 'severity', p_severity, 'subject', left(p_subject, 200));
    v_id := core.events_append('security:' || p_rule, 'security.alert', v_payload);
    perform audit.record(null, null, 'security.alert', v_payload || jsonb_build_object('event_id', v_id));
    return v_id;
end $$;
