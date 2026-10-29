-- billing.settings_set: staff set the enforcement numbers, all of them at once.
-- Callers: rada_api (staff with packages_edit).
-- Parameters: p_actor, p_trial_days (0..90), p_reminder_days (one to eight steps, strictly increasing, -31..90 days
-- from due), p_pause_after_days (1..90), p_reminder_at (the Nairobi time reminders go), p_mark_days (7..31, L5),
-- p_flag_bound_cents (1..10000000000, the solo checks), p_new_lookback_days (30..366, C3), p_version (as read).
-- Raises: RD403 from identity.assert_staff; RD400 settings_invalid; RD409 version_conflict.
-- Invariants:
--  1. A full update: every field is stated and none is null, so nothing resets by omission. issue_settle,
--     verify_mpesa and billing_from are not here: the first only a migration changes, the other two have their own
--     procedures under platform_settings.
--  2. Under the row lock and the version. The numbers apply when an action is taken, never to an issued invoice.
--  3. A change to reminder_days, pause_after_days or reminder_at wakes every account with an open invoice
--     (next_action_at := now(), locked in tenant_id order), so billing.account_settle recomputes its next action
--     under the new numbers.
--  4. Audited with the old and the new values. Returns the new version.
create or replace function billing.settings_set(p_actor uuid, p_trial_days integer, p_reminder_days integer[],
                                                p_pause_after_days integer, p_reminder_at time, p_mark_days integer,
                                                p_flag_bound_cents bigint, p_new_lookback_days integer,
                                                p_version integer)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_old billing.settings;
    v_version integer;
begin
    perform identity.assert_staff(p_actor, 'packages_edit');
    if p_trial_days is null or p_trial_days not between 0 and 90
       or not coalesce(billing.reminder_days_ok(p_reminder_days), false)
       or p_pause_after_days is null or p_pause_after_days not between 1 and 90
       or p_reminder_at is null
       or p_mark_days is null or p_mark_days not between 7 and 31
       or p_flag_bound_cents is null or p_flag_bound_cents not between 1 and 10000000000
       or p_new_lookback_days is null or p_new_lookback_days not between 30 and 366 then
        raise exception 'a setting is out of bounds or null (see billing.settings_set)'
            using errcode = 'RD400', hint = 'settings_invalid';
    end if;

    select * into v_old from billing.settings s where s.id for update;
    if v_old.version is distinct from p_version then
        raise exception 'the settings changed since they were read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    update billing.settings s
    set trial_days = p_trial_days, reminder_days = p_reminder_days, pause_after_days = p_pause_after_days,
        reminder_at = p_reminder_at, mark_days = p_mark_days, flag_bound_cents = p_flag_bound_cents,
        new_lookback_days = p_new_lookback_days, version = s.version + 1
    where s.id
    returning s.version into v_version;

    if (p_reminder_days, p_pause_after_days, p_reminder_at)
       is distinct from (v_old.reminder_days, v_old.pause_after_days, v_old.reminder_at) then
        update billing.accounts a
        set next_action_at = now()
        where a.tenant_id in (select x.tenant_id
                              from billing.accounts x
                              where exists (select 1 from billing.invoices i
                                            where i.tenant_id = x.tenant_id and i.status = 'open')
                              order by x.tenant_id
                              for update);
    end if;

    perform audit.record(p_actor, null, 'billing.settings_set', jsonb_build_object(
        'old', jsonb_build_object('trial_days', v_old.trial_days, 'reminder_days', v_old.reminder_days,
                                  'pause_after_days', v_old.pause_after_days, 'reminder_at', v_old.reminder_at,
                                  'mark_days', v_old.mark_days, 'flag_bound_cents', v_old.flag_bound_cents,
                                  'new_lookback_days', v_old.new_lookback_days),
        'new', jsonb_build_object('trial_days', p_trial_days, 'reminder_days', p_reminder_days,
                                  'pause_after_days', p_pause_after_days, 'reminder_at', p_reminder_at,
                                  'mark_days', p_mark_days, 'flag_bound_cents', p_flag_bound_cents,
                                  'new_lookback_days', p_new_lookback_days)));
    return v_version;
end $$;
