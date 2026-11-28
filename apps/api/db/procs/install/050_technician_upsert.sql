-- install.technician_upsert: record who employs a technician and which fleets they may be scheduled on.
-- Callers: rada_api.
-- Parameters: p_actor (staff with technicians_edit), p_user (an active technician user), p_employer,
-- p_fleets_allowed (null: every tenant; otherwise the tenants, never empty), p_active. Every one is required.
-- Raises: RD403 actor_unknown, actor_disabled, not_staff, permission_denied; RD404 user_unknown,
-- tenant_not_found; RD400 employer_invalid, fleets_invalid, active_invalid.
-- Invariants: the row is keyed by the user, so this is the one place a technician's employer and fleet list
-- change, and calling it again is an update rather than a second row. It is a full replace, so nothing has a
-- default: an omitted fleet list used to mean every tenant and an omitted flag used to reactivate, which let an
-- employer rename widen and revive a technician. An empty list is refused rather than read as every tenant; a
-- technician who may work nowhere is inactive. A tenant in p_fleets_allowed must exist, because a typo there
-- silently makes the technician unschedulable. Audited with the old and the new values.
drop function if exists install.technician_upsert(uuid, uuid, text, uuid[], boolean);
create or replace function install.technician_upsert(p_actor uuid, p_user uuid, p_employer text,
                                                     p_fleets_allowed uuid[], p_active boolean)
returns install.technician_t
language plpgsql volatile
security definer set search_path = pg_catalog, install
as $$
declare
    v_missing uuid;
    v_old install.technicians;
begin
    perform identity.assert_staff(p_actor, 'technicians_edit');
    if not exists (select 1 from identity.users u
                   where u.id = p_user and identity.holds_kind(u.id, array['technician']) and u.status = 'active') then
        raise exception 'not an active technician user' using errcode = 'RD404', hint = 'user_unknown';
    end if;
    if p_employer is null or length(btrim(p_employer)) not between 1 and 60 then
        raise exception 'employer must be 1..60 chars' using errcode = 'RD400', hint = 'employer_invalid';
    end if;
    if p_fleets_allowed is not null
       and (cardinality(p_fleets_allowed) = 0 or array_position(p_fleets_allowed, null) is not null) then
        raise exception 'fleets_allowed is null for every tenant or a list of tenants, never empty'
            using errcode = 'RD400', hint = 'fleets_invalid';
    end if;
    if p_active is null then
        raise exception 'active must be stated' using errcode = 'RD400', hint = 'active_invalid';
    end if;
    select f into v_missing from unnest(coalesce(p_fleets_allowed, '{}'::uuid[])) as s(f)
    where not exists (select 1 from tenancy.tenants t where t.id = s.f) limit 1;
    if v_missing is not null then
        raise exception 'no tenant %', v_missing using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    select t.* into v_old from install.technicians t where t.user_id = p_user for update;
    insert into install.technicians(user_id, employer, fleets_allowed, active)
    values (p_user, btrim(p_employer), p_fleets_allowed, p_active)
    on conflict (user_id) do update
        set employer = excluded.employer, fleets_allowed = excluded.fleets_allowed, active = excluded.active,
            updated_at = now();
    perform audit.record(p_actor, null, 'install.technician_upserted',
                         jsonb_build_object('user_id', p_user,
                                            'old', case when v_old.user_id is null then null
                                                        else jsonb_build_object('employer', v_old.employer,
                                                                                'fleets_allowed', to_jsonb(v_old.fleets_allowed),
                                                                                'active', v_old.active) end,
                                            'new', jsonb_build_object('employer', btrim(p_employer),
                                                                      'fleets_allowed', to_jsonb(p_fleets_allowed),
                                                                      'active', p_active)));
    return install.technician_row(p_user);
end $$;
