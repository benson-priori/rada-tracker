-- devices.list_rejected: trackers that tried to connect and were refused, newest first.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with inventory_view).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied.
-- Invariants: at most 500 rows; the table itself is bounded by devices.note_rejected and job_prune_rejected.
create or replace function devices.list_rejected(p_actor uuid)
returns setof devices.rejected_t
language plpgsql volatile
security definer set search_path = pg_catalog, devices
as $$
begin
    perform identity.assert_staff(p_actor, 'inventory_view');
    return query
        select r.imei, r.attempts, r.first_seen, r.last_seen, r.peer
        from devices.rejected_connections r
        order by r.last_seen desc
        limit 500;
end $$;
