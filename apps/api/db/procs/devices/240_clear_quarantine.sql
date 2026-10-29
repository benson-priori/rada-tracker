-- devices.clear_quarantine: staff decision that a quarantined tracker is trustworthy again.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit), p_imei, p_accept_iccid (true = the last attested ICCID becomes
-- the inventory ICCID).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 device_unknown;
-- RD409 iccid_in_use.
-- Invariants: positions already stored as quarantined stay flagged; audited with the decision taken.
create or replace function devices.clear_quarantine(p_actor uuid, p_imei text, p_accept_iccid boolean default false)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_dev devices.devices%rowtype;
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    select * into v_dev from devices.devices where imei = p_imei for update;
    if not found then
        raise exception 'device not in inventory' using errcode = 'RD404', hint = 'device_unknown';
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
                           'attested_iccid', v_dev.attested_iccid, 'previous_iccid', v_dev.sim_iccid));
end $$;
