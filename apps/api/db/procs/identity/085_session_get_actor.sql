-- identity.session_get_actor: resolve an access token hash to the acting principal, once per request.
-- Callers: rada_api.
-- Parameters: p_token_hash.
-- Raises: nothing (a malformed hash yields zero rows like an unknown one).
-- Invariants: staff_role is the staff role from identity.user_roles when the user holds the staff kind, else the
-- legacy value (the technician role for technicians); roles lists every kind held; kind stays the
-- legacy primary kind; zero rows unless the session is live (not revoked, within access, idle and absolute lifetimes) and
-- the user active; a hit bumps last_seen; memberships are read under bypass because the actor has no tenant yet;
-- one index probe on sessions.token_hash.
create or replace function identity.session_get_actor(p_token_hash text)
returns setof identity.actor_t
language plpgsql volatile
security definer set search_path = pg_catalog, identity
as $$
declare
    v_sid uuid;
    v_uid uuid;
    v_skind text;
    v_device uuid;
    v_ukind text;
    v_role text;
    v_cooling timestamptz;
    v_until timestamptz;
    v_memberships jsonb;
    v_roles text[];
begin
    if not identity.hash_ok(p_token_hash) then
        return;
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    update identity.sessions s set last_seen = now()
    from identity.users u
    where s.token_hash = p_token_hash and u.id = s.user_id and u.status = 'active' and s.revoked_at is null
      and now() <= s.access_expires_at and now() <= s.absolute_expires_at
      and now() <= s.last_seen + make_interval(secs => s.idle_seconds)
    returning s.id, s.user_id, s.kind, s.device_id, u.kind, u.staff_role, u.cooling_until
    into v_sid, v_uid, v_skind, v_device, v_ukind, v_role, v_cooling;
    if v_sid is null then
        return;
    end if;
    v_role := coalesce(identity.staff_role_of(v_uid), v_role);
    select array(select ur.kind from identity.user_roles ur where ur.user_id = v_uid order by ur.kind) into v_roles;
    select g.until into v_until from identity.stepup_grants g where g.session_id = v_sid and g.until > now();
    select coalesce(jsonb_agg(jsonb_build_object('tenant_id', m.tenant_id, 'role', m.role,
                                                 'vehicle_scope', to_jsonb(m.vehicle_scope))
                              order by m.created_at), '[]'::jsonb)
    into v_memberships
    from tenancy.memberships m where m.user_id = v_uid and m.status = 'active';
    return next (v_uid, v_ukind, v_role, v_memberships, v_until is not null, v_sid, v_until, v_cooling, v_device,
                 v_skind, v_roles)::identity.actor_t;
end $$;
