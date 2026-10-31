-- alerts.auto_zones_hold_set: staff set how many days a tenant's money alerts stay silent after its first automatic
-- zone set (alerts.job_trip_payment_alerts, invariant 7).
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_days (0 to 30; 0 switches the hold off).
-- Raises: RD403 from identity.assert_staff; RD400 hold_invalid.
-- Invariants: null is refused, never read as "off"; audited with the old and new value. An alert raised silently
-- during the hold stays silent when the hold ends: it was shown in the app, and an SMS days late is news to nobody.
create or replace function alerts.auto_zones_hold_set(p_actor uuid, p_days integer)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_old alerts.settings;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_days is null or p_days not between 0 and 30 then
        raise exception 'the hold is 0 to 30 days' using errcode = 'RD400', hint = 'hold_invalid';
    end if;
    select * into v_old from alerts.settings s where s.id for update;
    update alerts.settings s set auto_zones_hold_days = p_days, updated_at = now(), updated_by = p_actor
    where s.id;
    perform audit.record(p_actor, null, 'alerts.auto_zones_hold_set',
                         jsonb_build_object('old', v_old.auto_zones_hold_days, 'new', p_days));
end $$;
