-- The rules preview: the worker's nightly build of the trips as built next to the trips the rules in force and the
-- proposed rules would build on the same zones, and the owner's reads of it. Nothing here writes trips.trips. The
-- reads and the due list count only previews that replayed the rules in force (compares_current), so one built
-- before that side existed is never shown and never stops the next build.

-- trips.rules_proposal_active: the newest proposal, the rules the nightly preview replays.
-- Callers: rada_worker.
create or replace function trips.rules_proposal_active()
returns trips.rules_proposals
language sql stable
security definer set search_path = pg_catalog
as $$
    select p.* from trips.rules_proposals p order by p.version desc limit 1
$$;

-- trips.rules_proposal_termini: the zones proposal p_version treats as termini for fleet p_tenant, on top of the
-- fleet's published zones, for the proposal's side of the preview only.
-- Callers: rada_worker.
-- Returns one row per zone, by name; none when the proposal adds none for the fleet.
create or replace function trips.rules_proposal_termini(p_tenant uuid, p_version integer)
returns table(name text, lat double precision, lon double precision, radius_m integer, kind text)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select t.name, t.lat, t.lon, t.radius_m, t.kind
        from trips.rules_proposal_termini t
        where t.tenant_id = p_tenant and t.proposal_version = p_version
        order by t.name;
end
$$;

-- trips.rules_preview_tenants: the fleets whose preview is due.
-- Callers: rada_worker.
-- Parameters: p_since (a preview built at or after it is today's; the worker passes the start of the operating day
-- from its clock), p_limit 1..1000.
-- Returns active tenants with a vehicle fitted now and no preview that replayed the rules in force built since
-- p_since, the longest without one first.
-- Raises: RD400 limit_invalid.
create or replace function trips.rules_preview_tenants(p_since timestamptz, p_limit integer default 1)
returns table(tenant_id uuid)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
begin
    if p_since is null or p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'a since time and a limit of 1..1000 are needed' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select t.id
        from tenancy.tenants t
        left join lateral (select max(p.built_at) as last_at from trips.rules_previews p
                           where p.tenant_id = t.id and p.compares_current) l
            on true
        where t.status = 'active'
          and exists (select 1 from fleet.vehicle_devices d where d.tenant_id = t.id and d.effective_to is null)
          and (l.last_at is null or l.last_at < p_since)
        order by l.last_at nulls first, t.id
        limit p_limit;
end $$;

-- trips.rules_preview_save: one fleet's preview, written whole.
-- Callers: rada_worker.
-- Parameters: p_tenant; p_from and p_until, the window replayed (at most 8 days); p_zone_set_version, the zone set
-- both sides were judged on; p_live_engine and p_live_threshold_version, the rules the built trips came from;
-- p_proposal_version and p_proposed_engine, the rules replayed; p_vehicles, the vehicles replayed; p_trips, both
-- replayed sides, an array of at most 20000 objects with side (`current`, the rules in force, or `proposed`),
-- vehicle_id, started_at, ended_at, start_zone, end_zone, status, close_reason and distance_m.
-- Returns the new preview's id.
-- Raises: RD400 preview_invalid.
-- Invariants:
--  1. The built side is copied here from trips.trips (the closed trips of p_vehicles that started in the window), so
--     it is exactly what the fleet saw when the preview was built, each with the zone set it was judged on.
--  2. Every vehicle is the tenant's, and every replayed trip is one of p_vehicles' and starts in the window.
--  3. A replayed trip's day is its operating day (core.operating_day), as the engine stamps a built one, and its zone
--     set is p_zone_set_version, the one both replays ran on.
--  4. Only the newest seven previews of the tenant are kept; older ones go with their trips.
create or replace function trips.rules_preview_save(p_tenant uuid, p_from timestamptz, p_until timestamptz,
                                                   p_zone_set_version integer, p_live_engine integer,
                                                   p_live_threshold_version integer, p_proposal_version integer,
                                                   p_proposed_engine integer, p_vehicles uuid[], p_trips jsonb)
returns uuid
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_id uuid;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_tenant is null or p_vehicles is null or jsonb_typeof(p_trips) is distinct from 'array'
       or jsonb_array_length(p_trips) > 20000
       or exists (select 1 from jsonb_array_elements(p_trips) e
                  where jsonb_typeof(e) <> 'object' or (e ->> 'side') is null
                     or (e ->> 'side') not in ('current', 'proposed')) then
        raise exception 'a tenant, the vehicles and an array of at most 20000 current or proposed trips are needed'
            using errcode = 'RD400', hint = 'preview_invalid';
    end if;
    if exists (select 1 from unnest(p_vehicles) u(id)
               where not exists (select 1 from fleet.vehicles v where v.id = u.id and v.tenant_id = p_tenant)) then
        raise exception 'a vehicle is not this fleet''s' using errcode = 'RD400', hint = 'preview_invalid';
    end if;

    begin
        insert into trips.rules_previews(tenant_id, built_at, from_at, until_at, zone_set_version, live_engine,
                                         live_threshold_version, proposal_version, proposed_engine, compares_current)
        values (p_tenant, clock_timestamp(), p_from, p_until, p_zone_set_version, p_live_engine,
                p_live_threshold_version, p_proposal_version, p_proposed_engine, true)
        returning id into v_id;

        insert into trips.rules_preview_trips(preview_id, tenant_id, vehicle_id, side, operating_day, started_at,
                                              ended_at, start_zone, end_zone, status, close_reason, distance_m,
                                              zone_set_version)
        select v_id, p_tenant, t.vehicle_id, 'built', t.operating_day, t.started_at, t.ended_at, t.start_zone,
               t.end_zone, t.status, t.close_reason, round(t.distance_m)::integer, t.zone_set_version
        from trips.trips t
        where t.tenant_id = p_tenant and t.vehicle_id = any (p_vehicles) and t.status <> 'live'
          and t.started_at >= p_from and t.started_at < p_until;

        insert into trips.rules_preview_trips(preview_id, tenant_id, vehicle_id, side, operating_day, started_at,
                                              ended_at, start_zone, end_zone, status, close_reason, distance_m,
                                              zone_set_version)
        select v_id, p_tenant, x.vehicle_id, x.side, core.operating_day(x.started_at), x.started_at, x.ended_at,
               x.start_zone, x.end_zone, x.status, x.close_reason, round(x.distance_m)::integer, p_zone_set_version
        from jsonb_to_recordset(p_trips) x(side text, vehicle_id uuid, started_at timestamptz, ended_at timestamptz,
                                           start_zone text, end_zone text, status text, close_reason text,
                                           distance_m numeric);
    exception when not_null_violation or check_violation or foreign_key_violation or invalid_text_representation
                   or datetime_field_overflow or invalid_datetime_format or numeric_value_out_of_range then
        raise exception 'the preview does not fit its rules: %', sqlerrm using errcode = 'RD400', hint = 'preview_invalid';
    end;

    if exists (select 1 from trips.rules_preview_trips r
               where r.preview_id = v_id and r.side <> 'built'
                 and (r.vehicle_id <> all (p_vehicles) or r.started_at < p_from or r.started_at >= p_until)) then
        raise exception 'a replayed trip is not one of the vehicles replayed, or starts outside the window'
            using errcode = 'RD400', hint = 'preview_invalid';
    end if;

    delete from trips.rules_previews p
    where p.tenant_id = p_tenant
      and p.id not in (select k.id from trips.rules_previews k where k.tenant_id = p_tenant
                       order by k.built_at desc, k.id desc limit 7);
    return v_id;
end $$;

-- trips.rules_preview_latest: what the fleet's newest preview that replayed the rules in force compared.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: no row when the fleet has no preview yet.
create or replace function trips.rules_preview_latest(p_actor uuid, p_tenant uuid)
returns table(preview_id uuid, built_at timestamptz, from_at timestamptz, until_at timestamptz,
              zone_set_version integer, live_engine smallint, live_threshold_version integer,
              proposal_version integer, proposed_engine smallint, proposal_note text)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
begin
    perform tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    return query
        select p.id, p.built_at, p.from_at, p.until_at, p.zone_set_version, p.live_engine,
               p.live_threshold_version, p.proposal_version, p.proposed_engine, r.note
        from trips.rules_previews p
        join trips.rules_proposals r on r.version = p.proposal_version
        where p.tenant_id = p_tenant and p.compares_current
        order by p.built_at desc, p.id desc
        limit 1;
end $$;

-- trips.rules_preview_days: the newest preview, one row per vehicle and operating day, each side counted.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: a member with a vehicle_scope sees only their plates. At most the fleet's vehicles times the eight
-- days a preview spans. By plate, then the newest day first. A side with no trips that day counts 0.
-- built_zone_sets lists the zone sets that day's trips as built were judged on, lowest first, empty with none.
drop function if exists trips.rules_preview_days(uuid, uuid);
create or replace function trips.rules_preview_days(p_actor uuid, p_tenant uuid)
returns table(preview_id uuid, vehicle_id uuid, plate text, operating_day date,
              built_trips integer, built_done integer, built_km numeric, built_zone_sets integer[],
              current_trips integer, current_done integer, current_km numeric,
              proposed_trips integer, proposed_done integer, proposed_km numeric)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_preview uuid;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    select p.id into v_preview from trips.rules_previews p where p.tenant_id = p_tenant and p.compares_current
    order by p.built_at desc, p.id desc limit 1;
    return query
        select v_preview, r.vehicle_id, v.plate::text, r.operating_day,
               (count(*) filter (where r.side = 'built'))::integer,
               (count(*) filter (where r.side = 'built' and r.status = 'done'))::integer,
               round(coalesce(sum(r.distance_m) filter (where r.side = 'built'), 0) / 1000.0, 1),
               coalesce(array_agg(distinct r.zone_set_version order by r.zone_set_version)
                        filter (where r.side = 'built' and r.zone_set_version is not null), '{}'),
               (count(*) filter (where r.side = 'current'))::integer,
               (count(*) filter (where r.side = 'current' and r.status = 'done'))::integer,
               round(coalesce(sum(r.distance_m) filter (where r.side = 'current'), 0) / 1000.0, 1),
               (count(*) filter (where r.side = 'proposed'))::integer,
               (count(*) filter (where r.side = 'proposed' and r.status = 'done'))::integer,
               round(coalesce(sum(r.distance_m) filter (where r.side = 'proposed'), 0) / 1000.0, 1)
        from trips.rules_preview_trips r
        join fleet.vehicles v on v.id = r.vehicle_id
        where r.preview_id = v_preview and r.tenant_id = p_tenant
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        group by r.vehicle_id, v.plate, r.operating_day
        order by v.plate, r.operating_day desc;
end $$;

-- trips.rules_preview_day: every side's trips of one vehicle and operating day in the newest preview.
-- Callers: rada_api.
-- Parameters: p_actor (member with fleet_view), p_tenant, p_vehicle, p_day.
-- Raises: RD403 actor_unknown, actor_disabled, not_a_member, tenant_inactive, permission_denied.
-- Invariants: a vehicle outside the member's scope, of another fleet or unknown gives no rows, as in
-- trips.list_for_day. Built side first, then current, then proposed, each by started_at; at most 750 rows.
create or replace function trips.rules_preview_day(p_actor uuid, p_tenant uuid, p_vehicle uuid, p_day date)
returns table(preview_id uuid, side text, started_at timestamptz, ended_at timestamptz, start_zone text,
              end_zone text, status text, close_reason text, distance_m integer)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_m tenancy.membership_t;
    v_preview uuid;
begin
    v_m := tenancy.assert_member(p_actor, p_tenant, 'fleet_view');
    select p.id into v_preview from trips.rules_previews p where p.tenant_id = p_tenant and p.compares_current
    order by p.built_at desc, p.id desc limit 1;
    return query
        select v_preview, r.side, r.started_at, r.ended_at, r.start_zone, r.end_zone, r.status, r.close_reason,
               r.distance_m
        from trips.rules_preview_trips r
        join fleet.vehicles v on v.id = r.vehicle_id
        where r.preview_id = v_preview and r.tenant_id = p_tenant and r.vehicle_id = p_vehicle
          and r.operating_day = p_day
          and (v_m.vehicle_scope is null or v.plate = any(v_m.vehicle_scope))
        order by r.side, r.started_at
        limit 750;
end $$;
