-- identity.phone_auto_approvals_list: the technicians whose new phones are approved automatically now, soonest to end
-- first, for the staff phone-approvals screen.
-- Callers: rada_api (staff with technicians_view).
-- Parameters: p_actor (staff).
-- Raises: RD403 from identity.assert_staff.
-- Invariants: switches past their date are left out; at most 100 rows.
create or replace function identity.phone_auto_approvals_list(p_actor uuid)
returns table(user_id uuid, name text, phone text, until timestamptz, set_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.assert_staff(p_actor, 'technicians_view');
    return query
    select a.user_id, u.name, u.phone, a.until, a.set_at
    from identity.phone_auto_approvals a
    join identity.users u on u.id = a.user_id
    where a.until > now()
    order by a.until, a.user_id
    limit 100;
end $$;
