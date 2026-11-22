-- devices.correct_records: staff correct the inventory SIM and plate of trackers in one transaction, so SIMs crossed
-- at fitting can be swapped between two trackers without a hand-written write to the table.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit); p_corrections, an array of 1 to 10 objects, one per tracker, each
-- with imei and at least one of sim_iccid and plate (the values to set), each beside its expected_sim_iccid or
-- expected_plate (the value the clerk read; null means none). A field is changed only when its key is given. ICCIDs
-- are null or 18 to 22 digits; plates are null or pass fleet.plate_ok and are compared and stored as fleet.plate_norm
-- spells them. p_reason (1 to 200 characters after trimming) says why.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 reason_invalid,
-- corrections_invalid, iccid_invalid, plate_invalid; RD404 device_unknown; RD409 records_changed, iccid_in_use.
-- Invariants: every row of the call is locked in IMEI order before any is read, so two calls over the same trackers
-- cannot interleave or deadlock. A field that is neither its expected value nor already its target refuses
-- records_changed and nothing is written; a field already at its target is left alone, so a retry after a lost reply
-- writes and audits nothing more. The SIMs that change are cleared before any is set, so the trackers of one call can
-- swap SIMs under the unique ICCID; a target SIM held by a tracker outside the call, or given to two trackers, refuses
-- iccid_in_use. Quarantine and the attested ICCID are left to devices.attest_sim and devices.clear_quarantine. One
-- audit row devices.records_corrected per tracker that changed, under its fleet, meta {imei, attested_iccid, reason,
-- batch} plus sim_iccid {from, to} and plate {from, to} for the fields that changed. Returns every tracker of the call
-- as it now is, in call order.
create or replace function devices.correct_records(p_actor uuid, p_corrections jsonb, p_reason text)
returns setof devices.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_reason text := btrim(p_reason);
    v_batch jsonb;
    v_plan jsonb := '[]'::jsonb;
    v_c record;
    v_dev devices.devices%rowtype;
    v_to text;
    v_sim jsonb;
    v_plate jsonb;
    v_malformed boolean;
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    if v_reason is null or length(v_reason) not between 1 and 200 then
        raise exception 'a reason of 1..200 chars is required' using errcode = 'RD400', hint = 'reason_invalid';
    end if;
    v_malformed := case when jsonb_typeof(p_corrections) = 'array' then
                jsonb_array_length(p_corrections) not between 1 and 10
             or exists (select 1 from jsonb_array_elements(p_corrections) c(v)
                        where case when jsonb_typeof(c.v) = 'object' then
                                       jsonb_typeof(c.v -> 'imei') is distinct from 'string'
                                    or not (c.v ? 'sim_iccid' or c.v ? 'plate')
                                    or (c.v ? 'sim_iccid') <> (c.v ? 'expected_sim_iccid')
                                    or (c.v ? 'plate') <> (c.v ? 'expected_plate')
                                    or exists (select 1 from jsonb_each(c.v) e
                                               where e.key not in ('imei', 'sim_iccid', 'expected_sim_iccid', 'plate',
                                                                   'expected_plate')
                                                  or (e.key <> 'imei' and jsonb_typeof(e.value) not in ('string', 'null')))
                                   else true end)
             or (select count(distinct c.v ->> 'imei') from jsonb_array_elements(p_corrections) c(v))
                <> jsonb_array_length(p_corrections)
            else true end;
    if v_malformed then
        raise exception 'corrections are 1 to 10 trackers, each with an imei and a sim_iccid or plate beside its expected'
            using errcode = 'RD400', hint = 'corrections_invalid';
    end if;
    if exists (select 1 from jsonb_array_elements(p_corrections) c(v), jsonb_each_text(c.v) e
               where e.key in ('sim_iccid', 'expected_sim_iccid') and e.value !~ '^[0-9]{18,22}$') then
        raise exception 'iccid must be 18 to 22 digits' using errcode = 'RD400', hint = 'iccid_invalid';
    end if;
    if exists (select 1 from jsonb_array_elements(p_corrections) c(v), jsonb_each_text(c.v) e
               where e.key in ('plate', 'expected_plate') and e.value is not null
                 and not coalesce(fleet.plate_ok(e.value), false)) then
        raise exception 'plate must be 2 to 16 letters, digits, spaces or dashes, starting with a letter or digit'
            using errcode = 'RD400', hint = 'plate_invalid';
    end if;
    select jsonb_agg(c.v -> 'imei' order by c.n) into v_batch
    from jsonb_array_elements(p_corrections) with ordinality c(v, n);
    perform 1 from devices.devices d
    where d.imei in (select c.v ->> 'imei' from jsonb_array_elements(p_corrections) c(v))
    order by d.imei
    for update;
    for v_c in select c.v, c.v ->> 'imei' as imei
               from jsonb_array_elements(p_corrections) with ordinality c(v, n) order by c.n loop
        select * into v_dev from devices.devices d where d.imei = v_c.imei;
        if not found then
            raise exception 'tracker % is not in inventory', left(v_c.imei, 20)
                using errcode = 'RD404', hint = 'device_unknown';
        end if;
        v_sim := null;
        v_plate := null;
        if v_c.v ? 'sim_iccid' then
            v_to := v_c.v ->> 'sim_iccid';
            if v_dev.sim_iccid is distinct from v_to then
                if v_dev.sim_iccid is distinct from v_c.v ->> 'expected_sim_iccid' then
                    raise exception 'the SIM of % changed since it was read', v_dev.imei
                        using errcode = 'RD409', hint = 'records_changed';
                end if;
                v_sim := jsonb_build_object('from', v_dev.sim_iccid, 'to', v_to);
            end if;
        end if;
        if v_c.v ? 'plate' then
            v_to := fleet.plate_norm(v_c.v ->> 'plate');
            if v_dev.plate is distinct from v_to then
                if v_dev.plate is distinct from fleet.plate_norm(v_c.v ->> 'expected_plate') then
                    raise exception 'the plate of % changed since it was read', v_dev.imei
                        using errcode = 'RD409', hint = 'records_changed';
                end if;
                v_plate := jsonb_build_object('from', v_dev.plate, 'to', v_to);
            end if;
        end if;
        if v_sim is not null or v_plate is not null then
            v_plan := v_plan || jsonb_build_array(
                jsonb_build_object('imei', v_dev.imei, 'tenant', v_dev.tenant_id, 'attested_iccid', v_dev.attested_iccid)
                || case when v_sim is null then '{}'::jsonb else jsonb_build_object('sim_iccid', v_sim) end
                || case when v_plate is null then '{}'::jsonb else jsonb_build_object('plate', v_plate) end);
        end if;
    end loop;
    begin
        update devices.devices d set sim_iccid = null
        where d.imei in (select p.v ->> 'imei' from jsonb_array_elements(v_plan) p(v) where p.v ? 'sim_iccid');
        update devices.devices d
           set sim_iccid = case when p.v ? 'sim_iccid' then p.v -> 'sim_iccid' ->> 'to' else d.sim_iccid end,
               plate = case when p.v ? 'plate' then p.v -> 'plate' ->> 'to' else d.plate end,
               updated_at = now()
          from jsonb_array_elements(v_plan) p(v)
         where d.imei = p.v ->> 'imei';
    exception when unique_violation then
        raise exception 'a SIM in the correction is on a tracker outside it, or is given to two trackers'
            using errcode = 'RD409', hint = 'iccid_in_use';
    end;
    perform audit.record(p_actor, (p.v ->> 'tenant')::uuid, 'devices.records_corrected',
                         (p.v - 'tenant') || jsonb_build_object('reason', v_reason, 'batch', v_batch))
    from jsonb_array_elements(v_plan) p(v);
    return query
        select (devices.to_device_t(d)).*
        from jsonb_array_elements(p_corrections) with ordinality c(v, n)
        join devices.devices d on d.imei = c.v ->> 'imei'
        order by c.n;
end $$;
