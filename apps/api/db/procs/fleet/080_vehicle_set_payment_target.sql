-- fleet.vehicle_set_payment_target: point a vehicle's money at a till or a paybill, from an instant onwards.
-- Callers: rada_api (which also asserts step-up; the cooling period is enforced here as well).
-- Parameters: p_actor (member with payment_target_edit), p_tenant, p_vehicle, p_kind (till | paybill), p_till,
-- p_paybill, p_account_ref, p_effective_from (defaults to now(), never in the past).
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied, cooling_period;
-- RD404 vehicle_not_found; RD400 kind_invalid, target_invalid, effective_from_invalid; RD409 target_in_use,
-- shortcode_reserved.
-- Invariants: the database is the arbiter of the 24 h cooling period after a phone or device change, because
-- that window is the SIM-swap defence and a client check is not a defence. A till or paybill on Rada's collection
-- list, retired or not, is refused under core.collection_shortcode_lock, the lock core.collection_shortcode_add
-- takes, so a number is never Rada's and a vehicle's at once. The open row is closed at exactly the
-- instant the new one opens, so the two never overlap and a payment at any time resolves to one target. Setting
-- the same target again returns the row in force and writes nothing, so a retry is safe.
create or replace function fleet.vehicle_set_payment_target(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_kind text,
                                                            p_till text default null, p_paybill text default null,
                                                            p_account_ref text default null,
                                                            p_effective_from timestamptz default null)
returns fleet.payment_target_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_from timestamptz := coalesce(p_effective_from, now());
    v_cooling timestamptz;
    v_ref text;
    v_old fleet.vehicle_payment_targets;
    v_new fleet.vehicle_payment_targets;
begin
    perform fleet.visible_vehicle(p_actor, p_tenant, p_vehicle, 'payment_target_edit', true);
    perform set_config('app.bypass_rls', 'on', true);
    select u.cooling_until into v_cooling from identity.users u where u.id = p_actor;
    perform set_config('app.bypass_rls', 'off', true);
    if v_cooling is not null and v_cooling > now() then
        raise exception 'in the cooling period until %', v_cooling using errcode = 'RD403', hint = 'cooling_period';
    end if;
    if p_kind not in ('till', 'paybill') then
        raise exception 'kind must be till or paybill' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if p_kind = 'till' then
        if p_till !~ '^[0-9]{5,9}$' or p_paybill is not null or p_account_ref is not null then
            raise exception 'a till target is 5..9 digits and nothing else'
                using errcode = 'RD400', hint = 'target_invalid';
        end if;
        v_ref := p_till;
    else
        if p_paybill !~ '^[0-9]{5,9}$' or p_till is not null
           or btrim(coalesce(p_account_ref, '')) !~ '^[A-Za-z0-9 /-]{1,20}$' then
            raise exception 'a paybill target is 5..9 digits plus an account reference'
                using errcode = 'RD400', hint = 'target_invalid';
        end if;
        v_ref := p_paybill || '/' || btrim(p_account_ref);
    end if;
    if v_from < now() - interval '1 second' then
        raise exception 'effective_from may not be in the past' using errcode = 'RD400', hint = 'effective_from_invalid';
    end if;
    perform core.collection_shortcode_lock(coalesce(p_till, p_paybill));
    if exists (select 1 from core.collection_shortcodes c where c.shortcode = coalesce(p_till, p_paybill)) then
        raise exception 'that number is one of Rada''s own' using errcode = 'RD409', hint = 'shortcode_reserved';
    end if;
    select * into v_old from fleet.vehicle_payment_targets t
    where t.vehicle_id = p_vehicle and t.effective_to is null for update;
    if v_old.id is not null and v_old.kind = p_kind
       and v_old.till is not distinct from p_till and v_old.paybill is not distinct from p_paybill
       and v_old.account_ref is not distinct from nullif(btrim(p_account_ref), '') then
        return (v_old.id, v_old.vehicle_id, v_old.kind, v_old.till, v_old.paybill, v_old.account_ref,
                v_old.effective_from, v_old.effective_to, v_old.set_by, v_old.created_at)::fleet.payment_target_t;
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    if exists (select 1 from fleet.vehicle_payment_targets t
               where t.effective_to is null and t.vehicle_id <> p_vehicle
                 and ((p_kind = 'till' and t.kind = 'till' and t.till = p_till)
                   or (p_kind = 'paybill' and t.kind = 'paybill' and t.paybill = p_paybill
                       and upper(btrim(t.account_ref)) = upper(btrim(p_account_ref))))) then
        raise exception 'that payment target is already in force for another vehicle'
            using errcode = 'RD409', hint = 'target_in_use';
    end if;
    perform set_config('app.bypass_rls', 'off', true);
    if v_old.id is not null then
        if v_old.effective_from >= v_from then
            delete from fleet.vehicle_payment_targets t where t.id = v_old.id;
        else
            update fleet.vehicle_payment_targets t set effective_to = v_from where t.id = v_old.id;
        end if;
    end if;
    insert into fleet.vehicle_payment_targets(tenant_id, vehicle_id, kind, till, paybill, account_ref,
                                              effective_from, set_by)
    values (p_tenant, p_vehicle, p_kind, p_till, p_paybill, nullif(btrim(p_account_ref), ''), v_from, p_actor)
    returning * into v_new;
    perform audit.record(p_actor, p_tenant, 'fleet.payment_target_set',
                         jsonb_build_object('vehicle_id', p_vehicle, 'kind', p_kind, 'target', v_ref,
                                            'was', case when v_old.id is null then null
                                                        when v_old.kind = 'till' then v_old.till
                                                        else v_old.paybill || '/' || v_old.account_ref end,
                                            'effective_from', v_from));
    perform core.events_append('vehicle:' || p_vehicle::text, 'fleet.payment_target_set',
                               jsonb_build_object('tenant_id', p_tenant, 'vehicle_id', p_vehicle, 'kind', p_kind,
                                                  'target', v_ref, 'effective_from', v_from));
    return (v_new.id, v_new.vehicle_id, v_new.kind, v_new.till, v_new.paybill, v_new.account_ref,
            v_new.effective_from, v_new.effective_to, v_new.set_by, v_new.created_at)::fleet.payment_target_t;
end $$;
