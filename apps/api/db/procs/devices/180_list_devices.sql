-- devices.list_devices: inventory listing with optional filters.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_view), p_filter jsonb object with optional keys status (text),
-- tenant_id (uuid), online (boolean), imei (prefix), plate (prefix, case-insensitive), after_imei (0..15 digits),
-- limit (1..1000, default 200).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 filter_invalid.
-- Invariants: unknown filter keys are refused rather than ignored. Ordered by last_seen desc nulls last, imei; with
-- after_imei, by imei from just past it ('' for the first page), so a walk of the stock in pages neither skips nor
-- repeats a tracker whose last_seen moves between pages.
create or replace function devices.list_devices(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof devices.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
    v_status text;
    v_tenant uuid;
    v_online boolean;
    v_imei text;
    v_plate text;
    v_after text;
    v_limit integer;
begin
    perform identity.assert_staff(p_actor, 'inventory_view');
    if jsonb_typeof(v_f) <> 'object'
       or exists (select 1 from jsonb_object_keys(v_f) k
                  where k not in ('status', 'tenant_id', 'online', 'imei', 'plate', 'after_imei', 'limit'))
       or (v_f ? 'status' and jsonb_typeof(v_f->'status') <> 'string')
       or (v_f ? 'tenant_id' and jsonb_typeof(v_f->'tenant_id') <> 'string')
       or (v_f ? 'online' and jsonb_typeof(v_f->'online') <> 'boolean')
       or (v_f ? 'imei' and jsonb_typeof(v_f->'imei') <> 'string')
       or (v_f ? 'plate' and jsonb_typeof(v_f->'plate') <> 'string')
       or (v_f ? 'after_imei' and (jsonb_typeof(v_f->'after_imei') <> 'string'
                                   or v_f->>'after_imei' !~ '^[0-9]{0,15}$'))
       or (v_f ? 'limit' and jsonb_typeof(v_f->'limit') <> 'number') then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    begin
        v_tenant := (v_f->>'tenant_id')::uuid;
    exception when invalid_text_representation then
        raise exception 'tenant_id is not a uuid' using errcode = 'RD400', hint = 'filter_invalid';
    end;
    v_status := v_f->>'status';
    v_online := (v_f->>'online')::boolean;
    v_imei := v_f->>'imei';
    v_plate := upper(v_f->>'plate');
    v_after := v_f->>'after_imei';
    v_limit := greatest(1, least(coalesce((v_f->>'limit')::integer, 200), 1000));
    return query
        select (devices.to_device_t(d)).*
        from devices.devices d
        where (v_status is null or d.status = v_status)
          and (v_tenant is null or d.tenant_id = v_tenant)
          and (v_online is null or d.online = v_online)
          and (v_imei is null or d.imei like v_imei || '%')
          and (v_plate is null or d.plate like v_plate || '%')
          and (v_after is null or d.imei > v_after)
        order by case when v_after is null then d.last_seen end desc nulls last, d.imei
        limit v_limit;
end $$;
