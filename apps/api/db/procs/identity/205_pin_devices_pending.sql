-- identity.pin_devices_pending: the technicians' devices waiting for staff approval, oldest first, one page, each
-- with the technician who registered it.
-- Callers: rada_api.
-- Parameters: p_actor (technicians_view), p_user (null for every technician, or one), p_limit (1..100, default 100).
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD400 limit_invalid.
-- Invariants: never the secret hash. Technicians only, the one kind pin_device_register leaves pending. total counts
-- every match, not only the page, so the office can say how many wait beyond it. The technician's name, phone and
-- status are what install.technicians_list already shows staff with the same permission, so the read writes no audit
-- row (it replaces one identity.user_get, and one users.viewed row, per technician shown).
drop function if exists identity.pin_devices_pending(uuid);
create or replace function identity.pin_devices_pending(p_actor uuid, p_user uuid default null,
                                                        p_limit integer default 100)
returns table(device_id uuid, user_id uuid, name text, platform text, created_at timestamptz,
              technician_name text, technician_phone text, technician_status text, total bigint)
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
begin
    perform identity.assert_staff(p_actor, 'technicians_view');
    if p_limit is null or p_limit not between 1 and 100 then
        raise exception 'limit must be 1..100' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    return query
        select d.id, d.user_id, d.name, d.platform, d.created_at, u.name, u.phone, u.status, count(*) over ()
        from identity.devices d
        join identity.users u on u.id = d.user_id
        where d.status = 'pending' and identity.holds_kind(u.id, array['technician']) and (p_user is null or d.user_id = p_user)
        order by d.created_at, d.id
        limit p_limit;
end $$;
