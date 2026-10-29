-- identity.pin_devices_pending: every device waiting for staff approval, oldest first.
-- Callers: rada_api.
-- Parameters: p_actor (technicians_view).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied.
-- Invariants: never the secret hash.
create or replace function identity.pin_devices_pending(p_actor uuid)
returns setof identity.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.assert_staff(p_actor, 'technicians_view');
    return query
        select (identity.to_device_t(d)).* from identity.devices d where d.status = 'pending' order by d.created_at;
end $$;
