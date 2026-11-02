-- devices.job_prune_rejected: age out rejected-connection rows.
-- Callers: rada_worker (scheduled; repeated while a call returns p_limit).
-- Parameters: p_older_than (rows with last_seen before it are deleted; held to at most a day ago, and null deletes
-- nothing); p_limit (1..100000 rows per call, default 10000).
-- Raises: RD400 limit_invalid.
-- Invariants: returns the count; keeps the table bounded together with the plausible-IMEI rule in note_rejected. A
-- cut-off in the future or within the last day is held to a day ago, so a wrong clock or setting cannot empty the
-- table of the scanners it is tracking now. One call deletes at most p_limit rows, oldest first, so it stays a short
-- write after a scanner has grown the table. The cut-off is checked again on the row being deleted: a scanner whose
-- retry (note_rejected) refreshed last_seen while the prune waited on its row is kept, since a re-check after a
-- concurrent update reads only the outer conditions.
drop function if exists devices.job_prune_rejected(timestamptz);
create or replace function devices.job_prune_rejected(p_older_than timestamptz, p_limit integer default 10000)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
declare
    v_cut timestamptz := least(coalesce(p_older_than, '-infinity'), now() - interval '1 day');
    v_n integer;
begin
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    delete from devices.rejected_connections r
    where r.imei in (select x.imei from devices.rejected_connections x
                     where x.last_seen < v_cut
                     order by x.last_seen
                     limit p_limit)
      and r.last_seen < v_cut;
    get diagnostics v_n = row_count;
    return v_n;
end $$;
