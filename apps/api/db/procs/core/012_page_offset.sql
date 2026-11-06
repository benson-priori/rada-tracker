-- core.page_offset: how many rows a paged list skips, read from its filter.
-- Callers: the list and count procedures whose filter takes an offset.
-- Parameters: p_filter, a jsonb object; offset is a whole number from 0, at most nine digits.
-- Raises: RD400 filter_invalid.
-- Invariants: pure; reads no table. 0 when the filter has no offset. The digit bound means the cast cannot fail, so
-- a huge offset is a refused filter and never an unhandled error.
create or replace function core.page_offset(p_filter jsonb)
returns integer
language plpgsql immutable
security invoker set search_path = pg_catalog
as $$
begin
    if not p_filter ? 'offset' then
        return 0;
    end if;
    if jsonb_typeof(p_filter -> 'offset') <> 'number' or (p_filter ->> 'offset') !~ '^[0-9]{1,9}$' then
        raise exception 'offset is a whole number from 0' using errcode = 'RD400', hint = 'filter_invalid';
    end if;

    return (p_filter ->> 'offset')::integer;
end $$;
