-- identity.deletion_request_get: the caller's open account deletion request, so an app user who signs in again before
-- staff act sees that it was asked for and by when it will be done.
-- Callers: rada_api (GET /me/deletion-request).
-- Parameters: p_actor (the caller).
-- Raises: nothing.
-- Invariants: only the caller's own request; no row when none is open.
create or replace function identity.deletion_request_get(p_actor uuid)
returns table(id uuid, status text, reason text, requested_at timestamptz, due_by timestamptz)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select r.id, r.status, r.reason, r.requested_at, r.due_by
    from identity.deletion_requests r
    where r.user_id = p_actor and r.status = 'open'
$$;
