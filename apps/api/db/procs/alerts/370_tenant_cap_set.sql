-- alerts.tenant_cap_set: staff override the daily SMS cap of one tenant, or remove the override.
-- Callers: rada_api (staff with customers_edit).
-- Parameters: p_actor, p_tenant, p_sms_daily_cap (0..100000; 0 silences SMS for the tenant; null removes the
-- override, so the platform default applies).
-- Raises: RD403 from identity.assert_staff; RD400 cap_invalid; RD404 tenant_not_found.
-- Invariants: when the effective cap rises, the tenant's rows parked on tenant_cap and not yet expired wake at once
-- (they take a slot under the new cap at their next claim); a cut wakes nothing and takes nothing back. Audited
-- with the old and new effective caps and the rows woken.
create or replace function alerts.tenant_cap_set(p_actor uuid, p_tenant uuid, p_sms_daily_cap integer)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_old integer;
    v_new integer;
    v_woken integer := 0;
begin
    perform identity.assert_staff(p_actor, 'customers_edit');
    if p_sms_daily_cap is not null and p_sms_daily_cap not between 0 and 100000 then
        raise exception 'cap is 0 to 100000, or null for the default' using errcode = 'RD400', hint = 'cap_invalid';
    end if;
    perform 1 from tenancy.tenants t where t.id = p_tenant for no key update;
    if not found then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    v_old := alerts.tenant_sms_cap(p_tenant);
    if p_sms_daily_cap is null then
        delete from alerts.tenant_caps c where c.tenant_id = p_tenant;
    else
        insert into alerts.tenant_caps(tenant_id, sms_daily_cap, updated_by)
        values (p_tenant, p_sms_daily_cap, p_actor)
        on conflict (tenant_id) do update
            set sms_daily_cap = excluded.sms_daily_cap, updated_at = now(), updated_by = excluded.updated_by;
    end if;
    v_new := alerts.tenant_sms_cap(p_tenant);
    if v_new > v_old then
        update alerts.notifications n
        set not_before = now(), updated_at = now()
        where n.tenant_id = p_tenant and n.status = 'parked' and n.last_error = 'tenant_cap' and n.expires_at > now()
          and (n.not_before is null or n.not_before > now());
        get diagnostics v_woken = row_count;
    end if;
    perform audit.record(p_actor, p_tenant, 'alerts.tenant_cap_set', jsonb_build_object(
        'override', p_sms_daily_cap, 'old_cap', v_old, 'new_cap', v_new, 'woken', v_woken));
end $$;
