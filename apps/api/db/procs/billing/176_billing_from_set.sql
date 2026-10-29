-- billing.billing_from_set: staff set the instant billing starts (PM-1): no account opens before it.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_at (at least issue_settle ahead of now), p_reason (1..200 characters, no control or bidi
-- characters), p_version (the settings' version, as read).
-- Raises: RD403 from identity.assert_staff; RD400 from_invalid, reason_invalid; RD409 version_conflict,
-- billing_started (from the settings guard: the stored start is within issue_settle of now, or past, SEC-17).
-- Invariants: once billing has started its start never moves, by the trigger on billing.settings, so no account
-- opened under one start is left behind by another. Never null: a later start postpones. Under the row lock and the
-- version; audited with the reason. Returns the new version.
create or replace function billing.billing_from_set(p_actor uuid, p_at timestamptz, p_reason text, p_version integer)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, billing
as $$
declare
    v_old billing.settings;
    v_version integer;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if not coalesce(billing.text_ok(p_reason, 200), false) then
        raise exception 'a reason is 1 to 200 characters' using errcode = 'RD400', hint = 'reason_invalid';
    end if;

    select * into v_old from billing.settings s where s.id for update;
    if p_at is null or p_at < now() + v_old.issue_settle then
        raise exception 'billing starts at least % from now', v_old.issue_settle
            using errcode = 'RD400', hint = 'from_invalid';
    end if;
    if v_old.version is distinct from p_version then
        raise exception 'the settings changed since they were read' using errcode = 'RD409', hint = 'version_conflict';
    end if;
    update billing.settings s set billing_from = p_at, version = s.version + 1
    where s.id
    returning s.version into v_version;

    perform audit.record(p_actor, null, 'billing.billing_from_set', jsonb_build_object(
        'old', v_old.billing_from, 'new', p_at, 'reason', p_reason));
    return v_version;
end $$;
