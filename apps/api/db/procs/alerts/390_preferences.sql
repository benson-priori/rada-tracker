-- alerts.preferences_get: a member's own alert switches in a fleet.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant.
-- Returns one row per kind in alerts.switchable_kinds, in its order: the kind and whether it is on.
-- Raises: RD403 from tenancy.assert_member.
-- Invariants: read-only. Only the actor's own membership is read: there is no parameter naming another member, so
-- one member can neither read nor change another's switches. Every kind is on until the member turns it off.
create or replace function alerts.preferences_get(p_actor uuid, p_tenant uuid)
returns table(kind text, enabled boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query select s.kind, s.enabled from alerts.member_switches(p_tenant, p_actor) s;
end $$;

-- alerts.preferences_set: a member turns alert kinds on or off for themselves in a fleet.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_switches (an object of one or more kinds from
-- alerts.switchable_kinds, each true for on or false for off).
-- Returns every switch after the change, as alerts.preferences_get.
-- Raises: RD403 from tenancy.assert_member; RD400 preferences_invalid (not an object, empty, an unknown kind, or a
-- value that is not true or false).
-- Invariants: only the actor's own membership changes. A kind turned off is not queued for the member by
-- alerts.notify_members, a row already queued for it is failed recipient_muted at the claim, and alerts.list_for_tenant
-- leaves it out of their list; the alert itself is still raised for everyone else and opens by its id. Setting a
-- switch to what it is changes nothing; a change is audited with the switches sent.
create or replace function alerts.preferences_set(p_actor uuid, p_tenant uuid, p_switches jsonb)
returns table(kind text, enabled boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, alerts
as $$
declare
    v_on integer;
    v_off integer;
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    if p_switches is null or jsonb_typeof(p_switches) <> 'object' or p_switches = '{}'::jsonb
       or exists (select 1 from jsonb_each(p_switches) e
                  where jsonb_typeof(e.value) <> 'boolean'
                     or not exists (select 1 from alerts.switchable_kinds k where k.kind = e.key)) then
        raise exception 'switches are known alert kinds set to true or false' using errcode = 'RD400',
            hint = 'preferences_invalid';
    end if;
    delete from alerts.member_muted m
    where m.tenant_id = p_tenant and m.user_id = p_actor
      and m.kind in (select e.key from jsonb_each(p_switches) e where e.value = 'true'::jsonb);
    get diagnostics v_on = row_count;
    insert into alerts.member_muted(tenant_id, user_id, kind)
    select p_tenant, p_actor, e.key from jsonb_each(p_switches) e where e.value = 'false'::jsonb
    on conflict on constraint member_muted_pkey do nothing;
    get diagnostics v_off = row_count;
    if v_on + v_off > 0 then
        perform audit.record(p_actor, p_tenant, 'alerts.preferences_set', jsonb_build_object('switches', p_switches));
    end if;
    return query select s.kind, s.enabled from alerts.member_switches(p_tenant, p_actor) s;
end $$;
