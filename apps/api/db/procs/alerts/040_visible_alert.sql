-- alerts.visible_alert: load an alert the actor may act on, after asserting the membership and permission, and leave
-- the tenant RLS context for the calling procedure.
-- Callers: procedures only (alert_get, acknowledge, resolve).
-- Parameters: p_actor, p_tenant, p_alert, p_perm (the permission the caller needs), p_lock (select for update).
-- Raises: RD403 from tenancy.assert_member, then feature_off (the package lacks alerts); RD404 alert_not_found.
-- Invariants: the alert is read through the tenant policy, so another tenant's alert is alert_not_found. A member
-- with a vehicle scope sees an alert only when its vehicle's plate is in the scope; an alert with no vehicle is a
-- fleet-wide fact and is visible to unscoped members only. A money kind (alerts.is_money_kind) is visible only when
-- payments.sees_money, as the trip reads gate their money columns. Everything outside gets the same answer, so an
-- alert id cannot be probed.
create or replace function alerts.visible_alert(p_actor uuid, p_tenant uuid, p_alert uuid, p_perm text,
                                                p_lock boolean default false)
returns alerts.alerts
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_m tenancy.membership_t;
    v_a alerts.alerts;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, p_perm);
    perform billing.require_feature(p_tenant, 'alerts');
    if p_lock then
        select * into v_a from alerts.alerts a where a.id = p_alert and a.tenant_id = p_tenant for update;
    else
        select * into v_a from alerts.alerts a where a.id = p_alert and a.tenant_id = p_tenant;
    end if;
    if v_a.id is null
       or (v_m.vehicle_scope is not null
           and not exists (select 1 from fleet.vehicles v
                           where v.id = v_a.vehicle_id and v.plate = any(v_m.vehicle_scope)))
       or (alerts.is_money_kind(v_a.kind) and not payments.sees_money(v_m)) then
        raise exception 'no such alert' using errcode = 'RD404', hint = 'alert_not_found';
    end if;
    return v_a;
end $$;
