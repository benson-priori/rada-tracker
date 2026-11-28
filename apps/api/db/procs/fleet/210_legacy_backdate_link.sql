-- fleet.legacy_backdate_link: give a vehicle's tracker link the start its legacy history proves, and mark that
-- history for the bounded replay.
-- Callers: rada_api (radactl, a super with legacy_import).
-- Parameters: p_actor, p_vehicle, p_imei, p_from (the link's proven start), p_to (exclusive; null moves the
-- vehicle's open link of this device back to p_from, a time creates a closed link [p_from, p_to) for a tracker
-- that has since gone), p_commissioned_at (null leaves the device's date as it is).
-- Raises: RD403 from identity.assert_staff; RD400 imei_invalid, from_invalid, from_before_first_legacy,
-- from_after_seam, to_invalid, commissioned_invalid; RD404 vehicle_not_found, device_unknown; RD409
-- tenant_mismatch, device_retired, open_link_mismatch, already_backdated, link_overlap, trips_exist,
-- history_exists, engine_behind.
-- Invariants: the link never starts before the device's first legacy position, and never reaches its first native
-- one or now; it overlaps no other link of the vehicle or the device, so a trip at any time still resolves to one
-- device. The history span is [p_from, until), until being the open link's old start or p_to: the bounded replay
-- writes its trips (trips.history_apply) and trips.is_history keeps them out of the money. The live engine never
-- reads the span: its cursor is raised to just before the old start (a move) or to p_to (a closed link), so a
-- vehicle the engine has never served does not replay its history live, with events. That is refused while an
-- earlier link of the vehicle still holds a position the engine would read (engine_behind, the bound
-- trips.engine_work_list serves), and while any trip already starts
-- inside the span (trips_exist). The commissioned date only moves earlier. The vehicle row and its engine state are
-- locked, so two back-dates of one vehicle and a live engine batch serialize.
-- The first legacy fix and the seam are read as two separate minima, each of which walks the device's fixes from the
-- oldest on positions_dedupe's (imei, time) prefix and stops at the first row of the source it is after, rather than
-- as one aggregate with filters, which can stop at nothing and so read every fix the device had ever sent: the check
-- that a link starts inside the imported history grew with the history, and by now took seconds.
-- Returns the link's id. Audited.
create or replace function fleet.legacy_backdate_link(p_actor uuid, p_vehicle uuid, p_imei text, p_from timestamptz,
                                                      p_to timestamptz, p_commissioned_at timestamptz)
returns uuid
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_tenant uuid;
    v_dev devices.devices%rowtype;
    v_first timestamptz;
    v_seam timestamptz;
    v_open fleet.vehicle_devices;
    v_link uuid;
    v_was timestamptz;
    v_until timestamptz;
    v_floor timestamptz;
    v_cursor timestamptz;
begin
    perform identity.assert_staff(p_actor, 'legacy_import');
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    if p_from is null then
        raise exception 'the link needs a start' using errcode = 'RD400', hint = 'from_invalid';
    end if;
    if p_commissioned_at is not null and p_commissioned_at > now() then
        raise exception 'commissioning is in the past' using errcode = 'RD400', hint = 'commissioned_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle for update;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    select * into v_dev from devices.devices d where d.imei = p_imei;
    if not found then
        raise exception 'device % is not in inventory', p_imei using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_dev.tenant_id is distinct from v_tenant then
        raise exception 'the device is not in this vehicle''s fleet' using errcode = 'RD409', hint = 'tenant_mismatch';
    end if;
    if v_dev.status = 'retired' then
        raise exception 'the device is retired' using errcode = 'RD409', hint = 'device_retired';
    end if;

    select (select min(p.time) from telemetry.positions p where p.imei = p_imei and p.source = 'legacy'),
           (select min(p.time) from telemetry.positions p where p.imei = p_imei and p.source = 'native')
      into v_first, v_seam;
    if v_first is null or p_from < v_first then
        raise exception 'the link may not start before the first legacy record'
            using errcode = 'RD400', hint = 'from_before_first_legacy';
    end if;
    if p_from >= least(coalesce(v_seam, 'infinity'::timestamptz), now()) then
        raise exception 'the link''s start must come before Rada''s own records'
            using errcode = 'RD400', hint = 'from_after_seam';
    end if;

    if p_to is null then
        select * into v_open from fleet.vehicle_devices d
        where d.vehicle_id = p_vehicle and d.effective_to is null for update;
        if v_open.id is null or v_open.imei <> p_imei then
            raise exception 'the vehicle''s open link is not this device' using errcode = 'RD409', hint = 'open_link_mismatch';
        end if;
        if v_open.effective_from = p_from then
            raise exception 'the link already starts there' using errcode = 'RD409', hint = 'already_backdated';
        end if;
        if p_from > v_open.effective_from then
            raise exception 'the link''s start must come before Rada''s own records'
                using errcode = 'RD400', hint = 'from_after_seam';
        end if;
        v_was := v_open.effective_from;
        v_until := v_was;
        v_floor := v_was - interval '1 microsecond';
    else
        if p_to <= p_from or p_to > least(coalesce(v_seam, 'infinity'::timestamptz), now()) then
            raise exception 'the link ends after it starts and before Rada''s own records'
                using errcode = 'RD400', hint = 'to_invalid';
        end if;
        if exists (select 1 from fleet.vehicle_devices d
                   where d.vehicle_id = p_vehicle and d.imei = p_imei
                     and d.effective_from = p_from and d.effective_to = p_to) then
            raise exception 'the link already starts there' using errcode = 'RD409', hint = 'already_backdated';
        end if;
        v_until := p_to;
        v_floor := p_to;
    end if;

    if exists (select 1 from fleet.vehicle_devices d
               where (d.vehicle_id = p_vehicle or d.imei = p_imei) and d.id is distinct from v_open.id
                 and d.effective_from < v_until and coalesce(d.effective_to, 'infinity'::timestamptz) > p_from) then
        raise exception 'another link covers part of that time' using errcode = 'RD409', hint = 'link_overlap';
    end if;
    if exists (select 1 from trips.trips t
               where t.vehicle_id = p_vehicle and t.started_at >= p_from and t.started_at < v_until) then
        raise exception 'the vehicle already has a trip inside the history span'
            using errcode = 'RD409', hint = 'trips_exist';
    end if;

    insert into trips.engine_states(vehicle_id, tenant_id) values (p_vehicle, v_tenant) on conflict do nothing;
    select s.cursor_time into v_cursor from trips.engine_states s where s.vehicle_id = p_vehicle for update;
    if exists (select 1 from fleet.vehicle_devices d
               where d.vehicle_id = p_vehicle and d.id is distinct from v_open.id and d.effective_from < p_from
                 and exists (select 1 from telemetry.positions p
                             where p.imei = d.imei and not p.quarantined
                               and p.time > greatest(v_cursor, d.effective_from - interval '1 microsecond')
                               and p.time < coalesce(d.effective_to, 'infinity'::timestamptz))) then
        raise exception 'the trip engine has not yet read this vehicle''s earlier tracker'
            using errcode = 'RD409', hint = 'engine_behind';
    end if;
    if v_cursor is null or v_cursor < v_floor then
        update trips.engine_states s
        set state = '{}'::jsonb, cursor_time = v_floor, cursor_seq = 0, updated_at = now()
        where s.vehicle_id = p_vehicle;
    end if;

    insert into trips.history_spans as h (vehicle_id, imei, from_at, until)
    values (p_vehicle, p_imei, p_from, v_until)
    on conflict on constraint history_spans_pkey do update
        set from_at = least(h.from_at, excluded.from_at), until = greatest(h.until, excluded.until), updated_at = now()
        where h.imei = excluded.imei;
    if not found then
        raise exception 'the vehicle''s history belongs to another tracker' using errcode = 'RD409', hint = 'history_exists';
    end if;

    if p_to is null then
        update fleet.vehicle_devices d set effective_from = p_from where d.id = v_open.id;
        v_link := v_open.id;
    else
        insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to, linked_by)
        values (v_tenant, p_vehicle, p_imei, p_from, p_to, p_actor)
        returning id into v_link;
    end if;
    if p_commissioned_at is not null then
        update devices.devices d set commissioned_at = p_commissioned_at, updated_at = now()
        where d.imei = p_imei and (d.commissioned_at is null or d.commissioned_at > p_commissioned_at);
    end if;

    perform audit.record(p_actor, v_tenant, 'fleet.link_backdated',
                         jsonb_build_object('vehicle', p_vehicle, 'imei', p_imei, 'link', v_link, 'from', p_from,
                                            'to', p_to, 'was_from', v_was, 'commissioned_at', p_commissioned_at));
    return v_link;
end $$;
