-- alerts.tenant_sms_cap: how many SMS a tenant may be sent in one operating day: its override in alerts.tenant_caps,
-- else the platform default in alerts.settings.
-- Internal. The caller has set app.bypass_rls, because alerts.tenant_caps is under forced RLS.
create or replace function alerts.tenant_sms_cap(p_tenant uuid) returns integer
language sql stable
security definer set search_path = pg_catalog, alerts
as $$
    select coalesce((select c.sms_daily_cap from alerts.tenant_caps c where c.tenant_id = p_tenant),
                    (select s.tenant_daily_cap from alerts.settings s))
$$;
