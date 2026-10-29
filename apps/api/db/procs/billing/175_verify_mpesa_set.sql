-- billing.verify_mpesa_set: staff switch the verification of M-Pesa money on or off (SEC-03).
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_on, p_reason (1..200 characters, no control or bidi characters), p_version (the settings'
-- version, as read).
-- Raises: RD403 from identity.assert_staff; RD400 active_invalid (p_on null), reason_invalid; RD409 version_conflict.
-- Invariants: while it is off the daily reconciliation (5.9) is the only control on M-Pesa money, so the switch sits
-- with the platform's own settings, not with billing rights. Under the row lock and the version; audited with the
-- reason. From 0036, billing.job_invariants dates statement_pull_late_30m from the last switch back on (event
-- billing.verify_mpesa_set, meta keys old and new), so the event name and both keys are part of its contract.
-- Returns the new version.
create or replace function billing.verify_mpesa_set(p_actor uuid, p_on boolean, p_reason text, p_version integer)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_old billing.settings;
    v_version integer;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_on is null then
        raise exception 'on or off is always stated' using errcode = 'RD400', hint = 'active_invalid';
    end if;
    if not coalesce(billing.text_ok(p_reason, 200), false) then
        raise exception 'a reason is 1 to 200 characters' using errcode = 'RD400', hint = 'reason_invalid';
    end if;

    select * into v_old from billing.settings s where s.id for update;
    if v_old.version is distinct from p_version then
        raise exception 'the settings changed since they were read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    update billing.settings s set verify_mpesa = p_on, version = s.version + 1
    where s.id
    returning s.version into v_version;

    perform audit.record(p_actor, null, 'billing.verify_mpesa_set', jsonb_build_object(
        'old', v_old.verify_mpesa, 'new', p_on, 'reason', p_reason));
    return v_version;
end $$;
