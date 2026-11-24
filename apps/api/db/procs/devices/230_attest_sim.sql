-- devices.attest_sim: compare the ICCID a tracker reports with inventory; flag a mismatch.
-- Callers: rada_listener (once per session, when the tracker answers getimeiccid).
-- Parameters: p_imei, p_iccid (18..22 digits as parsed from the tracker reply).
-- Raises: RD400 iccid_invalid; RD404 device_unknown.
-- Invariants: a device with no ICCID on record binds to the first attested one; a mismatch (or an ICCID that
-- belongs to another device) records the reported ICCID, leaves an audit row (actor null) and a
-- device.attestation_failed event, and returns false. It never quarantines (the user's decision, 2026-11-08: flag
-- only, positions keep flowing); staff accept the reported SIM with devices.clear_quarantine(p_accept_iccid). A
-- match never clears a quarantine set earlier.
create or replace function devices.attest_sim(p_imei text, p_iccid text)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_dev devices.devices%rowtype;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_iccid is null or p_iccid !~ '^[0-9]{18,22}$' then
        raise exception 'iccid must be 18 to 22 digits' using errcode = 'RD400', hint = 'iccid_invalid';
    end if;
    select * into v_dev from devices.devices where imei = p_imei for update;
    if not found then
        raise exception 'device not in inventory' using errcode = 'RD404', hint = 'device_unknown';
    end if;
    if v_dev.sim_iccid is null then
        begin
            update devices.devices
               set sim_iccid = p_iccid, attested_iccid = p_iccid, attested_at = now(), updated_at = now()
             where imei = p_imei;
            perform audit.record(null, v_dev.tenant_id, 'devices.sim_bound',
                jsonb_build_object('imei', p_imei, 'iccid', p_iccid));
            return true;
        exception when unique_violation then
            null;
        end;
    elsif v_dev.sim_iccid = p_iccid then
        update devices.devices set attested_iccid = p_iccid, attested_at = now() where imei = p_imei;
        return true;
    end if;
    update devices.devices
       set attested_iccid = p_iccid, attested_at = now(), updated_at = now()
     where imei = p_imei;
    perform audit.record(null, v_dev.tenant_id, 'devices.attestation_failed',
        jsonb_build_object('imei', p_imei, 'expected', v_dev.sim_iccid, 'reported', p_iccid));
    perform core.events_append('device:' || p_imei, 'device.attestation_failed',
        jsonb_build_object('imei', p_imei, 'tenant_id', v_dev.tenant_id, 'expected', v_dev.sim_iccid, 'reported', p_iccid));
    return false;
end $$;
