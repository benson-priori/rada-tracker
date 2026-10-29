-- core.events_from_another_cluster: true when a stored event xid, or a cursor's acked or claimed xid, is at or
-- above this snapshot's xmax.
-- Internal. xmax is one past the highest completed xid, so every row another transaction committed here is below
-- it; only this transaction's own events can reach it, and they are left out. Anything else at or above it was
-- written by another cluster, which only a restore from a dump can produce.
create or replace function core.events_from_another_cluster() returns boolean
language sql stable
security definer set search_path = pg_catalog, core
as $$
    select coalesce((select max(e.xid) from core.events e
                     where e.xid is distinct from pg_current_xact_id_if_assigned())
                    >= pg_snapshot_xmax(pg_current_snapshot()), false)
        or exists (select 1 from core.event_cursors c
                   where c.last_xid >= pg_snapshot_xmax(pg_current_snapshot())
                      or c.claimed_xid >= pg_snapshot_xmax(pg_current_snapshot()))
$$;
