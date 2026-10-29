-- payments.cash_handin_set: what the conductor handed over in cash for a vehicle and operating day.
-- Callers: rada_api.
-- Parameters: p_actor (member with cash_record), p_tenant, p_vehicle, p_day, p_amount_cents, p_note (null for
-- none), p_expected_version (the version read with payments.cash_handin_get, null when it returned no row).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD404 vehicle_not_found; then RD403 feature_off (the package lacks payments); RD400 amount_invalid,
-- day_invalid, note_invalid; RD409 cash_handin_version.
-- Invariants: one row per vehicle and operating day, so calling it again corrects the figure rather than adding
-- a second hand-in. Every argument is stated and the call replaces the row, so nothing is cleared by leaving it
-- out. Two people correcting the same day cannot overwrite each other: a call states the version it read and is
-- refused when the row has moved on, or exists when the caller saw none, and each write adds one to it. A
-- correction is normal; a silent overwrite is not, so the audit row carries the old values and the new ones.
-- Money is integer cents with a ceiling. The day must be within the last 31 days and not in the future, because
-- a hand-in recorded against a month-old day is a mistake or a cover-up, and either way a human should be
-- involved.
drop function if exists payments.cash_handin_set(uuid, uuid, uuid, date, integer, text);
create or replace function payments.cash_handin_set(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date,
                                                    p_amount_cents integer, p_note text, p_expected_version integer)
returns payments.cash_handin_t
language plpgsql volatile
security definer set search_path = pg_catalog, payments
as $$
declare
    v_old payments.cash_handins;
    v_c payments.cash_handins;
    v_plate text;
begin
    v_plate := (fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'cash_record', false)).plate;
    perform billing.require_feature(p_tenant, 'payments');
    if p_amount_cents is null or p_amount_cents not between 0 and 10000000 then
        raise exception 'the amount is 0 to 10000000 cents' using errcode = 'RD400', hint = 'amount_invalid';
    end if;
    if p_day is null or p_day > core.operating_day(now()) or p_day < core.operating_day(now()) - 31 then
        raise exception 'the day must be within the last 31 days' using errcode = 'RD400', hint = 'day_invalid';
    end if;
    if p_note is not null and length(p_note) > 200 then
        raise exception 'a note is at most 200 chars' using errcode = 'RD400', hint = 'note_invalid';
    end if;
    select * into v_old from payments.cash_handins c
    where c.vehicle_id = p_vehicle and c.operating_day = p_day for update;
    if v_old.id is null and p_expected_version is null then
        insert into payments.cash_handins(tenant_id, vehicle_id, operating_day, amount_cents, note, by_user)
        values (p_tenant, p_vehicle, p_day, p_amount_cents, nullif(btrim(p_note), ''), p_actor)
        on conflict (vehicle_id, operating_day) do nothing
        returning * into v_c;
    elsif v_old.version = p_expected_version then
        update payments.cash_handins c
        set amount_cents = p_amount_cents, note = nullif(btrim(p_note), ''), by_user = p_actor,
            version = c.version + 1, updated_at = now()
        where c.id = v_old.id
        returning * into v_c;
    end if;
    if v_c.id is null then
        raise exception 'the hand-in has changed since it was read' using errcode = 'RD409',
            hint = 'cash_handin_version';
    end if;
    perform audit.record(p_actor, p_tenant, 'payments.cash_handin_set',
                         jsonb_build_object('vehicle_id', p_vehicle, 'operating_day', p_day,
                                            'amount_cents', p_amount_cents, 'was', v_old.amount_cents,
                                            'note', v_c.note, 'note_was', v_old.note, 'version', v_c.version));
    return (v_c.id, v_c.tenant_id, v_c.vehicle_id, v_plate, v_c.operating_day, v_c.amount_cents, v_c.note,
            v_c.by_user, v_c.updated_at, v_c.version)::payments.cash_handin_t;
end $$;
