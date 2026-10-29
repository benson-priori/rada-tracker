-- identity.pin_devices_list: the registered devices of the actor, or of any user for staff with technicians_view.
-- Callers: rada_api.
-- Parameters: p_actor, p_user (null or the actor for own devices).
-- Raises: RD403 actor_unknown, actor_disabled, permission_denied.
-- Invariants: never the secret hash; newest first.
create or replace function identity.pin_devices_list(p_actor uuid, p_user uuid default null)
returns setof identity.device_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_user uuid := coalesce(p_user, p_actor);
begin
    perform identity.actor_kind(p_actor);
    if v_user <> p_actor and not identity.staff_has(p_actor, 'technicians_view') then
        raise exception 'only own devices or technicians_view' using errcode = 'RD403', hint = 'permission_denied';
    end if;
    return query
        select (identity.to_device_t(d)).* from identity.devices d where d.user_id = v_user order by d.created_at desc;
end $$;
