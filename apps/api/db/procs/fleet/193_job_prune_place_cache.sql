-- fleet.job_prune_place_cache: delete expired place cache rows.
-- Callers: rada_worker (scheduled; repeated while a call returns p_limit).
-- Parameters: p_limit (1..100000 rows per call, default 10000).
-- Raises: RD400 limit_invalid.
-- Invariants: only rows already past expires_at go, blocked ones included, so nothing a read would serve is
-- deleted. One call deletes at most p_limit rows, so it is a short write. Uses place_cache_expires.
create or replace function fleet.job_prune_place_cache(p_limit integer default 10000)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_n integer;
begin
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    delete from fleet.place_cache c
    where (c.provider, c.cell_size, c.cell_lat, c.cell_lon) in (
        select x.provider, x.cell_size, x.cell_lat, x.cell_lon from fleet.place_cache x
        where x.expires_at <= now()
        order by x.expires_at
        limit p_limit);
    get diagnostics v_n = row_count;
    return v_n;
end $$;
