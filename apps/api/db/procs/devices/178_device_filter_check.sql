-- devices.device_filter_check: refuse a tracker filter with an unknown or mistyped key, before anything reads it.
-- Callers: devices.list_devices and devices.devices_count.
-- Parameters: p_filter: status, tenant_id (uuid), online (boolean), imei (prefix), plate (prefix), q (up to 16
-- characters), after_imei (0..15 digits), limit (a whole number), offset (a whole number from 0).
-- Raises: RD400 filter_invalid.
-- Invariants: pure; reads no table.
create or replace function devices.device_filter_check(p_filter jsonb)
returns void
language plpgsql immutable
security invoker set search_path = pg_catalog
as $$
begin
    if jsonb_typeof(p_filter) <> 'object'
       or exists (select 1 from jsonb_object_keys(p_filter) k
                  where k not in ('status', 'tenant_id', 'online', 'imei', 'plate', 'q', 'after_imei', 'limit',
                                  'offset'))
       or (p_filter ? 'status' and jsonb_typeof(p_filter -> 'status') <> 'string')
       or (p_filter ? 'tenant_id' and jsonb_typeof(p_filter -> 'tenant_id') <> 'string')
       or (p_filter ? 'online' and jsonb_typeof(p_filter -> 'online') <> 'boolean')
       or (p_filter ? 'imei' and jsonb_typeof(p_filter -> 'imei') <> 'string')
       or (p_filter ? 'plate' and jsonb_typeof(p_filter -> 'plate') <> 'string')
       or (p_filter ? 'q' and (jsonb_typeof(p_filter -> 'q') <> 'string' or length(p_filter ->> 'q') > 16))
       or (p_filter ? 'after_imei' and (jsonb_typeof(p_filter -> 'after_imei') <> 'string'
                                        or (p_filter ->> 'after_imei') !~ '^[0-9]{0,15}$'))
       or (p_filter ? 'limit' and (jsonb_typeof(p_filter -> 'limit') <> 'number'
                                   or (p_filter ->> 'limit') !~ '^[0-9]{1,9}$')) then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    begin
        perform (p_filter ->> 'tenant_id')::uuid;
    exception when invalid_text_representation then
        raise exception 'tenant_id is not a uuid' using errcode = 'RD400', hint = 'filter_invalid';
    end;
    perform core.page_offset(p_filter);
end $$;
