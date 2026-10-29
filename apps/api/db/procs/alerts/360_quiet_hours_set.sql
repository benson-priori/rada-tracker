-- alerts.quiet_hours_set: staff set the window in which only critical notifications are sent.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_start and p_end (Nairobi wall-clock times; equal times switch quiet hours off).
-- Raises: RD403 from identity.assert_staff; RD400 quiet_hours_invalid.
-- Invariants: null is refused, never read as "off"; the window may cross midnight; audited with the old and new
-- window. Nothing is parked by quiet hours (the claim filters on them), so nothing needs waking.
create or replace function alerts.quiet_hours_set(p_actor uuid, p_start time, p_end time)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_old alerts.settings;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_start is null or p_end is null then
        raise exception 'both times are required; equal times switch quiet hours off' using errcode = 'RD400',
            hint = 'quiet_hours_invalid';
    end if;
    select * into v_old from alerts.settings s where s.id for update;
    update alerts.settings s set quiet_start = p_start, quiet_end = p_end, updated_at = now(), updated_by = p_actor
    where s.id;
    perform audit.record(p_actor, null, 'alerts.quiet_hours_set', jsonb_build_object(
        'old', jsonb_build_object('start', v_old.quiet_start, 'end', v_old.quiet_end),
        'new', jsonb_build_object('start', p_start, 'end', p_end)));
end $$;
