-- fleet.vehicle_filter_check: refuse a vehicle filter with an unknown or mistyped key, before anything reads it.
-- Callers: fleet.vehicles_list and fleet.vehicles_count.
-- Parameters: p_filter: status, q, with_device (bool), limit (number), offset (a whole number from 0).
-- Raises: RD400 filter_invalid.
-- Invariants: pure; reads no table.
create or replace function fleet.vehicle_filter_check(p_filter jsonb)
returns void
language plpgsql immutable
security invoker set search_path = pg_catalog
as $$
begin
    if jsonb_typeof(p_filter) <> 'object'
       or exists (select 1 from jsonb_object_keys(p_filter) k
                  where k not in ('status', 'q', 'with_device', 'limit', 'offset'))
       or (p_filter ? 'status' and jsonb_typeof(p_filter -> 'status') <> 'string')
       or (p_filter ? 'q' and jsonb_typeof(p_filter -> 'q') <> 'string')
       or (p_filter ? 'with_device' and jsonb_typeof(p_filter -> 'with_device') <> 'boolean')
       or (p_filter ? 'limit' and jsonb_typeof(p_filter -> 'limit') <> 'number')
       or (p_filter ? 'offset' and (jsonb_typeof(p_filter -> 'offset') <> 'number'
                                    or (p_filter ->> 'offset') !~ '^[0-9]{1,9}$')) then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
end $$;
