-- alerts.raise_alert: record an incident about a tenant's fleet, once, and tell the members who manage alerts.
-- Callers: rada_worker (the rule jobs and the worker's own rules). Machine path, no actor.
-- Parameters: p_tenant; p_kind ([a-z_.], 1..34 characters, so alert.<kind> is a template); p_severity; p_dedupe_key
-- (names the incident, 1..200); p_title (1..120) and p_body (0..500), neither carrying a phone number; p_vehicle
-- and p_trip (optional, the trip must be the vehicle's); p_payload (object under 8 KiB); p_notify (null means
-- true); p_expires_in (how long the notifications may wait, 5 minutes..7 days).
-- Returns alert_id, is_new and how many notifications were queued.
-- Raises: RD400 kind_invalid, severity_invalid, dedupe_key_invalid, text_invalid, payload_invalid, expiry_invalid;
-- RD404 tenant_not_found, vehicle_not_found, trip_not_found.
-- Invariants:
--  1. One row per (tenant, dedupe_key). Raising a known incident again adds an occurrence and touches nothing
--     else, even when it was resolved: the key names the incident, and a new incident needs a new key. A rule
--     whose condition can end and come back keys the episode, not the object (payment_target_missing).
--  2. A new alert appends alerts.raised and fans out through alerts.notify_members with alerts_manage, in the
--     same transaction, so an alert is never stored without its notifications or the reverse. A money kind
--     (alerts.is_money_kind) reaches only members whose role also holds payments_view, as the app shows it only to
--     them.
--  3. The alert's operating day is its trip's, else today's, so "first of its kind for a vehicle in a day" is
--     about the day the trip ran.
create or replace function alerts.raise_alert(p_tenant uuid, p_kind text, p_severity text, p_dedupe_key text,
                                              p_title text, p_body text, p_vehicle uuid default null,
                                              p_trip uuid default null, p_payload jsonb default '{}'::jsonb,
                                              p_notify boolean default true,
                                              p_expires_in interval default interval '12 hours')
returns table(alert_id uuid, is_new boolean, notifications integer)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_a alerts.alerts;
    v_plate text;
    v_day date;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if p_kind is null or p_kind !~ '^[a-z_.]{1,34}$' then
        raise exception 'kind is 1 to 34 characters of [a-z_.]' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if p_severity is null or p_severity not in ('info', 'warning', 'critical') then
        raise exception 'severity is info, warning or critical' using errcode = 'RD400', hint = 'severity_invalid';
    end if;
    if p_dedupe_key is null or length(p_dedupe_key) not between 1 and 200 then
        raise exception 'dedupe key is 1 to 200 characters' using errcode = 'RD400', hint = 'dedupe_key_invalid';
    end if;
    if p_title is null or length(p_title) not between 1 and 120 or length(coalesce(p_body, '')) > 500
       or alerts.phone_shaped(p_title) or alerts.phone_shaped(coalesce(p_body, '')) then
        raise exception 'title 1 to 120 and body up to 500 characters, with no phone number' using errcode = 'RD400',
            hint = 'text_invalid';
    end if;
    if p_payload is null or jsonb_typeof(p_payload) <> 'object' or octet_length(p_payload::text) > 8192 then
        raise exception 'payload is an object under 8 KiB' using errcode = 'RD400', hint = 'payload_invalid';
    end if;
    if p_expires_in is null or p_expires_in not between interval '5 minutes' and interval '7 days' then
        raise exception 'expiry is 5 minutes to 7 days' using errcode = 'RD400', hint = 'expiry_invalid';
    end if;
    if not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if p_vehicle is not null then
        select v.plate into v_plate from fleet.vehicles v where v.id = p_vehicle and v.tenant_id = p_tenant;
        if not found then
            raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
        end if;
    end if;
    if p_trip is not null then
        select t.operating_day into v_day from trips.trips t
        where t.id = p_trip and t.vehicle_id = p_vehicle and t.tenant_id = p_tenant;
        if not found then
            raise exception 'no such trip on this vehicle' using errcode = 'RD404', hint = 'trip_not_found';
        end if;
    end if;

    insert into alerts.alerts as a(tenant_id, vehicle_id, trip_id, kind, severity, dedupe_key, title, body, payload,
                                   operating_day)
    values (p_tenant, p_vehicle, p_trip, p_kind, p_severity, p_dedupe_key, p_title, coalesce(p_body, ''), p_payload,
            coalesce(v_day, core.operating_day(now())))
    on conflict (tenant_id, dedupe_key) do nothing
    returning * into v_a;

    if v_a.id is null then
        update alerts.alerts a set occurrences = a.occurrences + 1, last_seen_at = now()
        where a.tenant_id = p_tenant and a.dedupe_key = p_dedupe_key
        returning a.id into alert_id;
        is_new := false;
        notifications := 0;
        return next;
        return;
    end if;

    perform core.events_append('alert:' || v_a.id::text, 'alerts.raised', jsonb_build_object(
        'alert_id', v_a.id, 'tenant_id', p_tenant, 'kind', p_kind, 'severity', p_severity, 'vehicle_id', p_vehicle,
        'trip_id', p_trip));
    alert_id := v_a.id;
    is_new := true;
    notifications := 0;
    if coalesce(p_notify, true) then
        notifications := alerts.notify_members(
            p_tenant, p_vehicle, 'alerts_manage', 'alert.' || p_kind,
            jsonb_build_object('alert_id', v_a.id, 'kind', p_kind, 'severity', p_severity, 'title', p_title,
                               'body', coalesce(p_body, ''), 'plate', v_plate),
            'alert:' || v_a.id::text, p_severity, p_expires_in, v_a.id);
    end if;
    return next;
end $$;
