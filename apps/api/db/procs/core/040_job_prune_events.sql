-- core.job_prune_events: delete outbox events that every registered consumer has acked and that are older than p_keep.
-- Callers: rada_worker (scheduled; repeated while a call returns p_limit).
-- Parameters: p_keep (interval, default 7 days; clamped to at least 1 hour); p_limit (1..100000 events per call).
-- Raises: RD400 limit_invalid.
-- Invariants: an event is never deleted before every consumer's cursor (xid, id) has passed it; with no consumer
-- registered nothing is deleted. Uses the BRIN index on created_at for the time boundary. core.events_rebase runs
-- first (one batch), and nothing is pruned until a restore is fully rebased, so events written after a restore are
-- never mistaken for acked ones. A parked event is kept, however old, until its park is done or its consumer retired.
-- One call deletes at most p_limit events, so it is a short write: a long one would hold the cluster-wide outbox
-- horizon and stall every consumer behind it. The page's ids are chosen first and deleted through the primary key
-- (`= any(array(...))`), so a call reads the page, not the table: `id in (select ... limit)` hash-joins over a scan
-- of every event on every call.
drop function if exists core.job_prune_events(interval);
create or replace function core.job_prune_events(p_keep interval default interval '7 days',
                                                 p_limit integer default 10000)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_xid xid8;
    v_id bigint;
    v_n bigint;
begin
    if p_limit is null or p_limit not between 1 and 100000 then
        raise exception 'the limit is 1..100000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform core.events_rebase(10000);
    if core.events_from_another_cluster() then
        return 0;
    end if;
    select c.last_xid, c.last_id into v_xid, v_id
    from core.event_cursors c order by c.last_xid, c.last_id limit 1;
    if not found then
        return 0;
    end if;
    with d as (
        delete from core.events e
        where e.id = any(array(select x.id from core.events x
                               where (x.xid, x.id) <= (v_xid, v_id)
                                 and x.created_at < now() - greatest(coalesce(p_keep, interval '7 days'),
                                                                     interval '1 hour')
                                 and not exists (select 1 from core.events_parked p where p.event_id = x.id)
                               limit p_limit))
        returning 1
    )
    select count(*) into v_n from d;
    return v_n;
end $$;
