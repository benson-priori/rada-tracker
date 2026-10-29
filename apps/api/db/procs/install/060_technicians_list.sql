-- install.technicians_list: the technicians staff can schedule, with whether each one can actually run a job.
-- Callers: rada_api.
-- Parameters: p_actor (staff with technicians_view), p_active (true lists only active ones).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied.
-- Invariants: has_device is the question that matters when scheduling: a technician without a registered mobile
-- device cannot sign in on the job app, so job_create refuses them. Never a hash or a secret.
create or replace function install.technicians_list(p_actor uuid, p_active boolean default true)
returns setof install.technician_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
begin
    perform identity.assert_staff(p_actor, 'technicians_view');
    return query
        select (install.technician_row(t.user_id)).*
        from install.technicians t
        join identity.users u on u.id = t.user_id
        where (p_active is not true or (t.active and u.status = 'active'))
        order by u.name;
end $$;
