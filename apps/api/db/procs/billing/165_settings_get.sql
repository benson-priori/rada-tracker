-- billing.settings_get: the enforcement numbers and their version, which settings_set, verify_mpesa_set and
-- billing_from_set all take (D1).
-- Callers: rada_api (staff with packages_view).
-- Parameters: p_actor.
-- Raises: RD403 from identity.assert_staff.
-- Invariants: read-only; the one row.
create or replace function billing.settings_get(p_actor uuid)
returns billing.settings_t
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v billing.settings_t;
begin
    perform identity.assert_staff(p_actor, 'packages_view');
    select s.trial_days, s.reminder_days, s.pause_after_days, s.reminder_at, s.mark_days, s.flag_bound_cents,
           s.new_lookback_days, s.issue_settle, s.verify_mpesa, s.billing_from, s.version
    into v
    from billing.settings s
    where s.id;
    return v;
end $$;
