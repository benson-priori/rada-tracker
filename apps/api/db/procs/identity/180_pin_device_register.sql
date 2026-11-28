-- identity.pin_device_register: register a mobile device for an owner user or technician.
-- Callers: rada_api.
-- Parameters: p_actor, p_session (the session registering, recorded in the audit row), p_device_id (chosen by the
-- app), p_secret_hash, p_name (1..60), p_platform (android | ios).
-- Raises: RD403 actor_unknown, actor_disabled, not_mobile_user; RD400 hash_invalid, platform_invalid, name_invalid;
-- RD409 device_exists.
-- Invariants: returns active, or pending for a technician who already holds an active device (the row is kept so
-- staff can approve it; a raise could not persist it); an active registration starts the 24 h cooling period;
-- audited. A technician whose phone auto-approval (identity.phone_auto_approvals) is still in date gets active at
-- once, as if staff approved it: their other active or pending devices are locked and lose their sessions, audited
-- identity.device_auto_approved.
create or replace function identity.pin_device_register(p_actor uuid, p_session uuid, p_device_id uuid, p_secret_hash text,
                                                        p_name text, p_platform text)
returns text
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_status text := 'active';
    v_until timestamptz;
    v_locked uuid[];
begin
    perform identity.actor_kind(p_actor);
    if not identity.holds_kind(p_actor, array['owner_user', 'technician']) then
        raise exception 'only owner users and technicians register devices' using errcode = 'RD403', hint = 'not_mobile_user';
    end if;
    if not identity.hash_ok(p_secret_hash) then
        raise exception 'secret hash must be 64 hex chars' using errcode = 'RD400', hint = 'hash_invalid';
    end if;
    if p_platform not in ('android', 'ios') then
        raise exception 'platform must be android or ios' using errcode = 'RD400', hint = 'platform_invalid';
    end if;
    if p_name is null or length(btrim(p_name)) not between 1 and 60 then
        raise exception 'name must be 1..60 chars' using errcode = 'RD400', hint = 'name_invalid';
    end if;
    if p_device_id is null or exists (select 1 from identity.devices d where d.id = p_device_id) then
        raise exception 'device id already registered' using errcode = 'RD409', hint = 'device_exists';
    end if;
    perform pg_advisory_xact_lock(hashtext('devices:' || p_actor::text));
    if identity.holds_kind(p_actor, array['technician'])
       and exists (select 1 from identity.devices d where d.user_id = p_actor and d.status = 'active') then
        select a.until into v_until from identity.phone_auto_approvals a where a.user_id = p_actor and a.until > now();
        if v_until is null then
            v_status := 'pending';
        else
            with others as (
                update identity.devices d set status = 'locked'
                where d.user_id = p_actor and d.status in ('active', 'pending')
                returning d.id
            ), revoked as (
                update identity.sessions s set revoked_at = now()
                where s.revoked_at is null and s.device_id in (select id from others)
                returning s.id
            ), dropped as (
                delete from identity.stepup_grants g where g.session_id in (select id from revoked)
            )
            select coalesce(array_agg(o.id order by o.id), '{}') into v_locked from others o;
        end if;
    end if;
    insert into identity.devices(id, user_id, secret_hash, name, platform, status, approved_at)
    values (p_device_id, p_actor, p_secret_hash, btrim(p_name), p_platform, v_status,
            case when v_status = 'active' then now() end);
    if v_until is not null then
        perform audit.record(p_actor, null, 'identity.device_auto_approved',
                             jsonb_build_object('device_id', p_device_id, 'until', v_until, 'locked', to_jsonb(v_locked)));
    end if;
    if v_status = 'active' then
        update identity.users u set cooling_until = now() + interval '24 hours', updated_at = now() where u.id = p_actor;
    end if;
    perform audit.record(p_actor, null, 'identity.device_registered',
                         jsonb_build_object('device_id', p_device_id, 'session_id', p_session, 'status', v_status,
                                            'platform', p_platform));
    return v_status;
end $$;
