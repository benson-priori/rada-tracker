-- devices.add_to_stock: put a tracker into inventory (status stock) or update one that is still in stock.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_edit), p_imei (15 digits, Luhn), p_model (devices.profiles.model),
-- p_sim (null or 18..22 digits), p_plate (optional label; upper-cased, spaces collapsed).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 imei_invalid,
-- imei_check_digit, iccid_invalid, model_unknown, plate_invalid; RD409 device_not_in_stock, iccid_in_use.
-- Invariants: a mistyped IMEI never enters inventory; an assigned device cannot be silently reset through
-- this path; the IMEI is removed from rejected_connections; audited.
create or replace function devices.add_to_stock(p_actor uuid, p_imei text, p_model text, p_sim text, p_plate text default null)
returns devices.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_plate text;
    v_status text;
    v_existing boolean;
    v_out devices.device_t;
begin
    perform identity.assert_staff(p_actor, 'inventory_edit');
    if p_imei is null or p_imei !~ '^[0-9]{15}$' then
        raise exception 'imei must be 15 digits' using errcode = 'RD400', hint = 'imei_invalid';
    end if;
    if not devices.luhn_ok(p_imei) then
        raise exception 'imei check digit is wrong; re-read the label' using errcode = 'RD400', hint = 'imei_check_digit';
    end if;
    if p_sim is not null and p_sim !~ '^[0-9]{18,22}$' then
        raise exception 'iccid must be 18 to 22 digits' using errcode = 'RD400', hint = 'iccid_invalid';
    end if;
    if not exists (select 1 from devices.profiles where model = p_model) then
        raise exception 'unknown model %', p_model using errcode = 'RD400', hint = 'model_unknown';
    end if;
    v_plate := nullif(upper(btrim(regexp_replace(coalesce(p_plate, ''), '[[:space:]]+', ' ', 'g'))), '');
    if v_plate is not null and v_plate !~ '^[A-Z0-9 -]{2,16}$' then
        raise exception 'plate must be 2 to 16 letters, digits, spaces or dashes' using errcode = 'RD400', hint = 'plate_invalid';
    end if;
    select status into v_status from devices.devices where imei = p_imei for update;
    v_existing := found;
    if v_existing and v_status <> 'stock' then
        raise exception 'device is % and cannot be re-added to stock', v_status using errcode = 'RD409', hint = 'device_not_in_stock';
    end if;
    begin
        insert into devices.devices as d (imei, model, sim_iccid, plate)
        values (p_imei, p_model, p_sim, v_plate)
        on conflict (imei) do update
            set model = excluded.model,
                sim_iccid = coalesce(excluded.sim_iccid, d.sim_iccid),
                plate = coalesce(excluded.plate, d.plate),
                updated_at = now();
    exception when unique_violation then
        raise exception 'that SIM is already on another device' using errcode = 'RD409', hint = 'iccid_in_use';
    end;
    delete from devices.rejected_connections where imei = p_imei;
    perform audit.record(p_actor, null, 'devices.stock_added',
        jsonb_build_object('imei', p_imei, 'model', p_model, 'sim_iccid', p_sim, 'plate', v_plate, 'existing', v_existing));
    select (devices.to_device_t(d)).* into v_out from devices.devices d where d.imei = p_imei;
    return v_out;
end $$;
