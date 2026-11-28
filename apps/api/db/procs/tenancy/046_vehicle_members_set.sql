-- tenancy.vehicle_members_set: say which members a vehicle belongs to, from the vehicle's side. The member-first
-- counterpart is tenancy.member_set_role, which writes one member's whole scope; this one writes one plate across
-- the whole team in a single transaction.
-- Callers: rada_api.
-- Parameters: p_actor (team_manage), p_tenant, p_vehicle, p_users (the members this vehicle belongs to; an empty
-- array means no member is scoped to it, which is a legitimate answer and no error).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied;
-- RD400 users_required, member_unknown; RD404 vehicle_not_found.
-- Invariants: a member whose vehicle_scope is null sees every vehicle, so such a member is left untouched on both
-- sides of the call: naming them adds nothing and leaving them out takes nothing away, because turning null into an
-- explicit list would silently cut their access to every vehicle nobody mentioned here. Only members with an
-- explicit scope are rewritten, and only those whose scope actually changes, so updated_at marks real changes.
-- Removing the last plate from a scope stores the empty array, never null, for the reason member_set_role refuses
-- an empty scope: null means every vehicle and an owner who unticked every plate meant the opposite. A plate
-- outside the actor's own scope, and a vehicle of another tenant, both answer vehicle_not_found, so neither can be
-- probed; the vehicle row is locked for the transaction, so a plate cannot change under the rewrite. p_users null
-- is refused rather than read as empty, so a caller that left the argument out cannot clear the whole team. Every
-- id in p_users must be an active member of this tenant; one that is not refuses the whole call with
-- member_unknown, which is RD400 about the ids named, never the RD403 not_a_member that is about the actor itself.
-- The vehicle comes from fleet.visible_vehicle rather than a read of its own: which vehicles an actor may act on is
-- fleet's rule, and a second copy of an authorization rule is worse than this schema reaching into fleet for it.
-- The owner's row is treated like any other: in practice the owner's scope is null and therefore untouched, and no
-- role changes here, so owner_immutable does not apply. The membership and the permission are asserted before any argument is judged,
-- so a stranger learns nothing about the vehicle or the team. Audited once, with the plate, `was` (the members who
-- held the plate in an explicit scope, in id order) and `members` (the list asked for, deduplicated); a member whose
-- scope is null never appears in `was`, holding the vehicle through no list at all.
create or replace function tenancy.vehicle_members_set(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_users uuid[])
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, tenancy
as $$
declare
    v_v fleet.vehicles;
    v_plate text;
    v_users uuid[];
    v_before uuid[];
begin
    v_v := fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'team_manage', true);
    if p_users is null then
        raise exception 'the members this vehicle belongs to are required; an empty list means none'
            using errcode = 'RD400', hint = 'users_required';
    end if;
    v_plate := fleet.plate_norm(v_v.plate);
    select coalesce(array_agg(distinct s.u), '{}'::uuid[]) into v_users
    from unnest(p_users) as s(u) where s.u is not null;
    if exists (select 1 from unnest(v_users) as s(u)
               where not exists (select 1 from tenancy.memberships m
                                 where m.tenant_id = p_tenant and m.user_id = s.u and m.status = 'active')) then
        raise exception 'every member named must be an active member of this fleet'
            using errcode = 'RD400', hint = 'member_unknown';
    end if;
    select array_agg(m.user_id order by m.user_id) into v_before
    from tenancy.memberships m
    where m.tenant_id = p_tenant and m.status = 'active'
      and m.vehicle_scope is not null and v_plate = any(m.vehicle_scope);
    update tenancy.memberships m
    set vehicle_scope = case
            when m.user_id = any(v_users)
                then (select array_agg(distinct s.plate order by s.plate)
                      from unnest(m.vehicle_scope || v_plate) as s(plate))
            else (select coalesce(array_agg(s.plate order by s.plate), '{}'::text[])
                  from unnest(m.vehicle_scope) as s(plate) where s.plate <> v_plate)
        end,
        updated_at = now()
    where m.tenant_id = p_tenant and m.status = 'active' and m.vehicle_scope is not null
      and (m.user_id = any(v_users)) <> (v_plate = any(m.vehicle_scope));
    perform audit.record(p_actor, p_tenant, 'tenancy.vehicle_members_set',
                         jsonb_build_object('vehicle_id', p_vehicle, 'plate', v_plate,
                                            'was', to_jsonb(coalesce(v_before, '{}'::uuid[])),
                                            'members', to_jsonb(v_users)));
end $$;
