-- alerts.notification_enqueue: queue one notification for one named member of a tenant.
-- Callers: rada_worker.
-- Parameters: p_tenant, p_user, p_template, p_params, p_dedupe_key, p_channel (sms), p_severity, p_expires_in.
-- Returns the notification's id and status, and whether this call created it.
-- Raises: RD400 channel_invalid, template_invalid (also an alert.<kind> template) and those of alerts.check_notice;
-- RD404 tenant_not_found, user_not_found.
-- Invariants: an alert.<kind> template is queued only by alerts.raise_alert through alerts.notify_members, with its
-- alert, so a money alert's text never reaches a member without payments_view through a row the claim cannot gate;
-- the user must be an active member of the tenant and an active user; idempotent on
-- (tenant, user, channel, dedupe_key), so a repeat returns the existing row, whatever its status, with
-- is_new = false.
create or replace function alerts.notification_enqueue(p_tenant uuid, p_user uuid, p_template text, p_params jsonb,
                                                       p_dedupe_key text, p_channel text default 'sms',
                                                       p_severity text default 'info',
                                                       p_expires_in interval default interval '72 hours')
returns table(notification_id bigint, status text, is_new boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if p_channel is null or p_channel not in ('sms') then
        raise exception 'channel is sms' using errcode = 'RD400', hint = 'channel_invalid';
    end if;
    perform alerts.check_notice(p_template, p_params, p_dedupe_key, p_severity, p_expires_in);
    if p_template like 'alert.%' then
        raise exception 'an alert''s template is queued only with its alert' using errcode = 'RD400',
            hint = 'template_invalid';
    end if;
    if not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if not exists (select 1 from tenancy.memberships m
                   join identity.users u on u.id = m.user_id and u.status = 'active'
                   where m.tenant_id = p_tenant and m.user_id = p_user and m.status = 'active') then
        raise exception 'not an active member of the tenant' using errcode = 'RD404', hint = 'user_not_found';
    end if;

    insert into alerts.notifications as n(tenant_id, user_id, channel, template, params, dedupe_key, severity,
                                          not_before, expires_at)
    values (p_tenant, p_user, p_channel, p_template, p_params, p_dedupe_key, p_severity, now(), now() + p_expires_in)
    on conflict (tenant_id, user_id, channel, dedupe_key) do nothing
    returning n.id, n.status into notification_id, status;
    if found then
        is_new := true;
    else
        select n.id, n.status into notification_id, status
        from alerts.notifications n
        where n.tenant_id = p_tenant and n.user_id = p_user and n.channel = p_channel and n.dedupe_key = p_dedupe_key;
        is_new := false;
    end if;
    return next;
end $$;
