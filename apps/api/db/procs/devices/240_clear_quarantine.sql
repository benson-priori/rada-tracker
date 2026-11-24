-- devices.clear_quarantine: staff decision that a quarantined tracker is trustworthy again.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit), p_imei, p_accept_iccid (true = the last attested ICCID becomes
-- the inventory ICCID), p_expected_iccid (the attested ICCID the clerk was shown; required with p_accept_iccid,
-- not read without it).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 expected_iccid_required;
-- RD404 device_unknown; RD409 attestation_changed, iccid_in_use.
-- Invariants: positions already stored as quarantined stay flagged; audited with the decision taken, and with the
-- expected ICCID only when it was checked. With p_accept_iccid the ICCID written is the one the clerk saw: a newer
-- attestation under the row lock, or none, refuses with attestation_changed and writes nothing.
drop function if exists devices.clear_quarantine(uuid, text, boolean);
create or replace function devices.clear_quarantine(p_actor uuid, p_imei text, p_accept_iccid boolean default false,
                                                    p_expected_iccid text default null)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_dev devices.devices%rowtype;
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    if coalesce(p_accept_iccid, false) and p_expected_iccid is null then
        raise exception 'accepting the SIM needs the ICCID that was read'
            using errcode = 'RD400', hint = 'expected_iccid_required';
    end if;
    select * into v_dev from devices.devices where imei = p_imei for update;
    if not found then
        raise exception 'device not in inventory' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if coalesce(p_accept_iccid, false) and p_expected_iccid is distinct from v_dev.attested_iccid then
        raise exception 'the tracker reported another SIM since it was read'
            using errcode = 'RD409', hint = 'attestation_changed';
    end if;
    begin
        update devices.devices
           set quarantined = false,
               sim_iccid = case when coalesce(p_accept_iccid, false) and attested_iccid is not null
                                then attested_iccid else sim_iccid end,
               updated_at = now()
         where imei = p_imei;
    exception when unique_violation then
        raise exception 'that SIM is already on another device' using errcode = 'RD409', hint = 'iccid_in_use';
    end;
    perform audit.record(p_actor, v_dev.tenant_id, 'devices.quarantine_cleared',
        jsonb_build_object('imei', p_imei, 'accepted_iccid', coalesce(p_accept_iccid, false),
                           'attested_iccid', v_dev.attested_iccid, 'previous_iccid', v_dev.sim_iccid)
        || case when coalesce(p_accept_iccid, false) then jsonb_build_object('expected_iccid', p_expected_iccid)
                else '{}'::jsonb end);
end $$;
