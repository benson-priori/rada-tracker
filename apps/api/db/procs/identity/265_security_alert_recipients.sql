-- identity.security_alert_recipients: who the worker texts about a security alert. A guarded SMS wording change
-- names the staff to tell in its alert's `notify`; every other rule tells the supers.
-- Callers: rada_worker (the security notice consumer, driven by the security.alert event).
-- Parameters: p_users, the user ids the alert names; null for every active super.
-- Raises: nothing.
-- Invariants: only staff with status active are returned, so a disabled, unknown or non-staff id in p_users is
-- dropped and a disabled super is never told. An empty array returns no rows; it never widens to the supers. One
-- row per user, by user id. phone may be null (staff sign in by email); the caller logs those by id, never a number.
create or replace function identity.security_alert_recipients(p_users uuid[] default null)
returns table(user_id uuid, phone text)
language sql stable
security definer set search_path = pg_catalog, identity
as $$
    select u.id, u.phone
    from identity.users u join identity.user_roles r on r.user_id = u.id and r.kind = 'staff'
    where u.status = 'active'
      and case when p_users is null then r.role = 'super' else u.id = any(p_users) end
    order by u.id
$$;
