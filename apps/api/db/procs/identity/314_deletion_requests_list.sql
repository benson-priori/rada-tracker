-- identity.deletion_requests_list: the open account deletion requests, oldest first, for staff to complete or decline
-- before each is due.
-- Callers: rada_api (staff with customers_view).
-- Parameters: p_actor, p_after_requested_at and p_after_id (keyset: the last row of the page before, or null for the
-- first page), p_limit (1..100).
-- Raises: RD403 from identity.assert_staff; RD400 limit_invalid.
-- Invariants: paged in the database on deletion_requests_queue (requested_at, id); open requests only.
create or replace function identity.deletion_requests_list(p_actor uuid, p_after_requested_at timestamptz default null,
                                                           p_after_id uuid default null, p_limit integer default 50)
returns table(id uuid, user_id uuid, kind text, name text, phone text, email text, reason text,
              requested_at timestamptz, due_by timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.assert_staff(p_actor, 'customers_view');
    if p_limit is null or p_limit not between 1 and 100 then
        raise exception 'the limit is 1..100' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
    select r.id, r.user_id, u.kind, u.name, u.phone, u.email, r.reason, r.requested_at, r.due_by
    from identity.deletion_requests r
    join identity.users u on u.id = r.user_id
    where r.status = 'open'
      and (p_after_requested_at is null
           or (r.requested_at, r.id)
              > (p_after_requested_at, coalesce(p_after_id, '00000000-0000-0000-0000-000000000000'::uuid)))
    order by r.requested_at, r.id
    limit p_limit;
end $$;
