-- fleet.staff_vehicle_filter_check: refuse an office vehicle filter with an unknown or mistyped key, before
-- anything reads it.
-- Callers: fleet.staff_vehicles_list and fleet.staff_vehicles_count.
-- Parameters: p_filter: status, q (up to 60 characters, long enough for a fleet name), limit (number),
-- offset (a whole number from 0).
-- Raises: RD400 filter_invalid.
-- Invariants: pure; reads no table. Unknown keys are refused rather than ignored, so a mistyped filter never
-- silently widens the list.
create or replace function fleet.staff_vehicle_filter_check(p_filter jsonb)
returns void
language plpgsql immutable
security invoker set search_path = pg_catalog
as $$
begin
    if jsonb_typeof(p_filter) <> 'object'
       or exists (select 1 from jsonb_object_keys(p_filter) k
                  where k not in ('status', 'q', 'limit', 'offset'))
       or (p_filter ? 'status' and jsonb_typeof(p_filter -> 'status') <> 'string')
       or (p_filter ? 'q' and (jsonb_typeof(p_filter -> 'q') <> 'string' or length(p_filter ->> 'q') > 60))
       or (p_filter ? 'limit' and jsonb_typeof(p_filter -> 'limit') <> 'number') then
        raise exception 'unknown or mistyped filter key' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    perform core.page_offset(p_filter);
end $$;
