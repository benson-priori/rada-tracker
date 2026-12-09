-- Which rules build a fleet's trips from which day (0092): the staff switch that puts a reviewed proposal live, and
-- the worker's read of the rules in force at a time.

-- trips.rules_adopt: a staff super puts proposal p_proposal live for fleet p_tenant from the operating day starting
-- at p_live_from, or with p_proposal null returns the fleet to the rules in force from then.
-- Callers: rada_api (staff with engine_thresholds), through `radactl trips go-live`.
-- Parameters: p_actor, p_tenant, p_proposal (null for the rules in force), p_live_from (a start of an operating day,
-- 00:00 UTC, still to come).
-- Returns the row written.
-- Raises: RD403 from identity.assert_staff; RD404 tenant_not_found, rules_proposal_unknown; RD400
-- rules_live_from_invalid; RD409 rules_engine_mismatch (the proposal is for another engine than the fleet's).
-- Invariants:
--  1. Append-only: a change of mind is a new row, so the history says which rules built every trip. For one fleet the
--     row with the latest live_from at or before a time is in force then, and of two for the same day the later one.
--  2. Only a day still to come, so no trip already built changes rules, and only a fleet already on the proposal's
--     engine, so this switch never changes the engine as well. Audited.
create or replace function trips.rules_adopt(p_actor uuid, p_tenant uuid, p_proposal integer, p_live_from timestamptz)
returns trips.rules_adoptions
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_engine integer;
    v_row trips.rules_adoptions;
begin
    perform identity.assert_staff(p_actor, 'engine_thresholds');
    perform set_config('app.bypass_rls', 'on', true);
    if p_tenant is null or not exists (select 1 from tenancy.tenants t where t.id = p_tenant) then
        raise exception 'no such tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if p_live_from is null or p_live_from <= now() or (p_live_from at time zone 'UTC')::time <> time '00:00' then
        raise exception 'the rules change at the start of an operating day still to come'
            using errcode = 'RD400', hint = 'rules_live_from_invalid';
    end if;
    if p_proposal is not null then
        select p.engine_version into v_engine from trips.rules_proposals p where p.version = p_proposal;
        if not found then
            raise exception 'no such proposal' using errcode = 'RD404', hint = 'rules_proposal_unknown';
        end if;
        if v_engine <> trips.engine_version_for(p_tenant) then
            raise exception 'the proposal is for another engine than the fleet''s'
                using errcode = 'RD409', hint = 'rules_engine_mismatch';
        end if;
    end if;
    insert into trips.rules_adoptions(tenant_id, proposal_version, live_from, set_by)
    values (p_tenant, p_proposal, p_live_from, p_actor)
    returning * into v_row;
    perform audit.record(p_actor, p_tenant, 'trips.rules_adopt',
                         jsonb_build_object('proposal', p_proposal, 'live_from', p_live_from));
    return v_row;
end $$;

-- trips.rules_adoptions_for: a fleet's rules history, the newest change first, for the staff switch's dry run.
-- Callers: rada_api (staff with engine_thresholds).
-- Raises: RD403 from identity.assert_staff.
create or replace function trips.rules_adoptions_for(p_actor uuid, p_tenant uuid)
returns setof trips.rules_adoptions
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    perform identity.assert_staff(p_actor, 'engine_thresholds');
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select a.* from trips.rules_adoptions a
        where a.tenant_id = p_tenant
        order by a.live_from desc, a.id desc
        limit 100;
end $$;

-- trips.rules_in_force_for: the proposal building fleet p_tenant's trips at p_at, with its engine, its overrides and
-- the termini it adds for the fleet (trips.rules_proposal_termini rows as a JSON array, by name), in one read.
-- Callers: rada_worker (the trip runner asks at the start of the operating day of a batch's positions, a re-run at
-- the start of the day it rebuilds, so a day is built and rebuilt by the same rules).
-- Returns one row, or none while the rules in force build the fleet's trips.
-- Raises: nothing.
create or replace function trips.rules_in_force_for(p_tenant uuid, p_at timestamptz)
returns table(proposal_version integer, engine_version integer, overrides jsonb, live_from timestamptz, termini jsonb)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select p.version, p.engine_version::integer, p.overrides, a.live_from,
               coalesce((select jsonb_agg(to_jsonb(t) order by t.name)
                         from trips.rules_proposal_termini(p_tenant, p.version) t), '[]'::jsonb)
        from (select a.proposal_version, a.live_from from trips.rules_adoptions a
              where a.tenant_id = p_tenant and a.live_from <= p_at
              order by a.live_from desc, a.id desc
              limit 1) a
        join trips.rules_proposals p on p.version = a.proposal_version;
end $$;
