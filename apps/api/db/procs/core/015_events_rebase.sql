-- core.events_rebase: put the outbox back in order after a dump was restored into a new cluster.
-- Callers: db/post_migrate.sql (as rada_owner, no limit), and core.events_claim and core.job_prune_events at entry
-- (one batch each), so a restore heals itself even if the worker starts before the migrate. No process role may
-- call it directly.
-- Parameters: p_limit, the most events one call rewrites (null: all of them).
-- Returns: the number of events rewritten; 0 when nothing came from another cluster (the normal case, two index
-- reads) or when another call is rebasing right now.
-- Invariants:
--  1. A dump keeps the stored xids while a new cluster counts its own from the start, so an event written after
--     the restore would sort behind every cursor. In the cluster that wrote them, no committed xid can be at or
--     above pg_snapshot_xmax, so one that is marks a restore (core.events_from_another_cluster); nothing else
--     triggers the rebase.
--  2. Nothing pending is lost. Each restored cursor moves to just before the first event still pending for it, and
--     never past its own last_id, so every pending event, and every event written since the restore (its id is
--     above every restored one), lands after the cursor. The cursors move once, in the first call, while every
--     restored event still has its old xid to judge by: only a cursor whose own xid came from another cluster
--     moves, and after the move none does. Then the restored events take xid 0, like the rows from before 0021, at
--     most p_limit per call; events written in this cluster keep their xid. The price is redelivery of the few
--     acked events between a cursor's first pending id and its last_id, which at-least-once already allows. A
--     claimed pair from another cluster is forgotten in the same call, so the consumer claims again before an ack
--     or a park can move it.
--  3. No table lock: appends never wait for a rebase, because a new event's xid is below this cluster's xmax and the
--     rewrite only touches xids at or above it. Calls serialise on a transaction advisory lock; one that finds it
--     held rewrites nothing. Until the last restored event is rewritten core.events_claim delivers nothing, since a
--     delivery ordered across half-rewritten xids could pass an event that has yet to move below the cursor.
--  4. A batch's ids are chosen first (events_by_xid) and rewritten through the primary key (`= any(array(...))`), so
--     a call reads its batch, not the table: `id in (select ... limit)` hash-joins over a scan of every event.
drop function if exists core.events_rebase();
create or replace function core.events_rebase(p_limit integer default null) returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, core
as $$
declare
    v_xmax xid8;
    v_cursors integer;
    v_events bigint;
begin
    if not core.events_from_another_cluster() then
        return 0;
    end if;
    if not pg_try_advisory_xact_lock(hashtextextended('core.events_rebase', 0)) then
        return 0;
    end if;
    v_xmax := pg_snapshot_xmax(pg_current_snapshot());
    update core.event_cursors c
    set last_xid = '0',
        last_id = least(c.last_id,
                        coalesce((select min(e.id) from core.events e
                                  where (e.xid, e.id) > (c.last_xid, c.last_id)) - 1, c.last_id)),
        updated_at = now()
    where c.last_xid >= v_xmax;
    get diagnostics v_cursors = row_count;
    update core.event_cursors c set claimed_xid = null, claimed_id = null where c.claimed_xid >= v_xmax;
    update core.events e set xid = '0'
    where e.id = any(array(select r.id from core.events r
                           where r.xid >= v_xmax and r.xid is distinct from pg_current_xact_id_if_assigned()
                           order by r.xid, r.id
                           limit p_limit));
    get diagnostics v_events = row_count;
    raise warning 'core.events rebased after a restore into a new cluster: % events, % cursors', v_events, v_cursors;
    return v_events;
end $$;
