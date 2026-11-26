-- alerts.notify_members: queue an SMS notification, and a push one beside it, for every member of a tenant who should hear about something.
-- Callers: rada_worker (install, payments and billing notices), alerts.raise_alert.
-- Parameters: p_tenant; p_vehicle (null for a fleet-wide notice); p_permission (a tenant permission the recipient's
-- role must hold: alerts_manage, vehicles_edit, payments_view, billing_manage); p_template; p_params; p_dedupe_key;
-- p_severity; p_expires_in; p_alert (the alert this is about, if any).
-- Returns how many notifications were new.
-- Raises: RD400 permission_invalid and those of alerts.check_notice; RD404 tenant_not_found, vehicle_not_found,
-- alert_not_found.
-- Invariants:
--  1. A recipient is an active member of the tenant, whose user is active, and who is alerts.recipient_entitled:
--     the role holds p_permission and the vehicle scope covers the vehicle. A null scope covers everything; a
--     fleet-wide notice reaches unscoped members only, so a conductor scoped to one plate hears about that plate
--     and nothing else. A notice about a money alert (p_alert's kind is alerts.is_money_kind) also needs the role's
--     payments_view. The row keeps the permission, the vehicle and the alert, and the claim applies the rule again.
--     A member who turned the alert's kind off for themselves (alerts.member_muted) is skipped; the claim applies
--     that rule again too.
--  2. Idempotent per recipient on (tenant, user, channel, dedupe_key): a repeat queues nothing and returns 0, and
--     a member added since the first call is queued by the second.
--  3. No phone number or push token is read or stored here; the claim resolves it at send time. A push row is
--     queued only for a recipient identity.push_destination finds now, the rule the claim sends by: a live token
--     on an active device that still holds a live mobile session. Members without the app, and members whose
--     phone was signed out, locked or expired, get the SMS alone.
create or replace function alerts.notify_members(p_tenant uuid, p_vehicle uuid, p_permission text, p_template text,
                                                 p_params jsonb, p_dedupe_key text, p_severity text default 'info',
                                                 p_expires_in interval default interval '72 hours',
                                                 p_alert uuid default null)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_plate text;
    v_money boolean := false;
    v_kind text;
    v_n integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    perform alerts.check_notice(p_template, p_params, p_dedupe_key, p_severity, p_expires_in);
    if p_permission is null
       or not exists (select 1 from identity.permission_matrix pm
                      where pm.kind = 'owner_user' and pm.perm = p_permission) then
        raise exception 'not a tenant permission' using errcode = 'RD400', hint = 'permission_invalid';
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
    if p_alert is not null then
        select alerts.is_money_kind(a.kind), a.kind into v_money, v_kind from alerts.alerts a
        where a.id = p_alert and a.tenant_id = p_tenant;
        if not found then
            raise exception 'no such alert' using errcode = 'RD404', hint = 'alert_not_found';
        end if;
    end if;

    insert into alerts.notifications(tenant_id, user_id, alert_id, channel, template, params, dedupe_key, severity,
                                     not_before, expires_at, permission, vehicle_id)
    select p_tenant, m.user_id, p_alert, c.channel, p_template, p_params, p_dedupe_key, p_severity, now(),
           now() + p_expires_in, p_permission, p_vehicle
    from tenancy.memberships m
    join identity.users u on u.id = m.user_id and u.status = 'active'
    cross join lateral (select 'sms'::text as channel
                        union all
                        select 'push' where exists (select 1 from identity.push_destination(m.user_id))) c
    where m.tenant_id = p_tenant and m.status = 'active'
      and alerts.recipient_entitled(m.role, m.vehicle_scope, p_permission, v_plate, v_money)
      and not alerts.member_muted(p_tenant, m.user_id, v_kind)
    on conflict (tenant_id, user_id, channel, dedupe_key) do nothing;
    get diagnostics v_n = row_count;
    return v_n;
end $$;
