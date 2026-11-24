-- core.search_term: what a list search looks for: upper case with the spaces gone, so a plate or reference is found
-- however it was typed.
-- Callers: the matching and list procedures of a searchable list.
-- Parameters: p_q, the text typed, null when none; p_max, the longest search the caller takes, null when its filter
-- check already held it.
-- Raises: RD400 filter_invalid.
-- Invariants: pure; reads no table. Null when nothing is left to look for, so a search of spaces is no search.
create or replace function core.search_term(p_q text, p_max integer default null)
returns text
language plpgsql immutable
security invoker set search_path = pg_catalog
as $$
begin
    if length(p_q) > p_max then
        raise exception 'a search is up to % characters', p_max using errcode = 'RD400', hint = 'filter_invalid';
    end if;

    return nullif(regexp_replace(upper(p_q), '\s', '', 'g'), '');
end $$;
