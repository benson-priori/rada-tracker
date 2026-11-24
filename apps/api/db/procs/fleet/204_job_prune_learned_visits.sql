-- fleet.job_prune_learned_visits: delete old learned-place visit rows.
-- Callers: rada_worker (daily; repeated while a call returns p_limit).
-- Parameters: p_keep (at least 30 days, default 180 days); p_limit (1..100000 rows per call, default 10000).
-- Raises: RD400 window_invalid, limit_invalid.
-- Invariants: a place's visits is a lifetime total and is not reduced; visits_7d reads only the last week. One call
-- deletes at most p_limit rows, oldest first (learned_place_visits_by_at), so it is a short write; the page's trips
-- are chosen first and deleted through the primary key (`= any(array(...))`), so a call reads the page, not the
-- table (`in (select ... limit)` can hash-join over a scan of the whole table). A pruned trip
-- could be counted again only by an event redelivered after p_keep, and the outbox keeps events far less long.
create or replace function fleet.job_prune_learned_visits(p_keep interval default '180 days',
                                                          p_limit integer default 10000)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_n integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_keep is null or p_keep < interval '30 days' then
        raise exception 'learned-place visits are kept at least 30 days' using errcode = 'RD400', hint = 'window_invalid';
    end if;
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    delete from fleet.learned_place_visits v
    where v.trip_id = any(array(select x.trip_id from fleet.learned_place_visits x
                                where x.at < now() - p_keep
                                order by x.at
                                limit p_limit));
    get diagnostics v_n = row_count;
    return v_n;
end $$;
