-- Learned routes (0059): the runs between two termini that the worker's weekly learning finds, each a child of a
-- published zone set. The worker publishes them as a new version of the set; a publish of zones carries them over.

-- fleet.zone_routes_json: a set's learned routes as the engine reads them.
-- Callers: fleet.zone_set_for_engine. Security invoker, so it reads under its caller's RLS context.
-- Parameters: p_set.
-- Returns [{"id", "origin", "destination", "confidence", "checkpoints": [{"lat", "lon"}]}] by origin, destination and
-- id, where origin and destination are ids of main zones of p_set and the checkpoints are in driving order; [] when
-- nothing was learned.
create or replace function fleet.zone_routes_json(p_set uuid)
returns jsonb
language sql stable
security invoker set search_path = pg_catalog, fleet
as $$
    select coalesce(jsonb_agg(jsonb_build_object(
                         'id', r.id, 'origin', r.origin_zone, 'destination', r.destination_zone,
                         'confidence', r.confidence,
                         'checkpoints', (select jsonb_agg(jsonb_build_object('lat', c.lat, 'lon', c.lon) order by c.idx)
                                         from fleet.zone_route_checkpoints c where c.route_id = r.id))
                     order by r.origin_zone, r.destination_zone, r.id), '[]'::jsonb)
    from fleet.zone_routes r where r.zone_set_id = p_set
$$;

-- fleet.zone_route_end: the zone of a set that stands for a zone of an older set.
-- Callers: fleet.zone_routes_carry, fleet.zone_names_set. Security invoker, so it reads under its caller's RLS context.
-- Parameters: p_set, p_zone (a zone of another set of the same tenant).
-- Returns the zone of p_set with p_zone's automatic key, else the only zone of p_set with its name (trimmed, any
-- case), else the only one that has its name among its other names, else the only one with its centre, else null: the
-- last two are p_zone renamed.
create or replace function fleet.zone_route_end(p_set uuid, p_zone uuid)
returns uuid
language sql stable
security invoker set search_path = pg_catalog, fleet
as $$
    select coalesce(
        (select n.id from fleet.zones o
         join fleet.zones n on n.zone_set_id = p_set and n.auto_key = o.auto_key
         where o.id = p_zone),
        (select (array_agg(n.id))[1] from fleet.zones o
         join fleet.zones n on n.zone_set_id = p_set and lower(btrim(n.name)) = lower(btrim(o.name))
         where o.id = p_zone
         having count(*) = 1),
        (select (array_agg(n.id))[1] from fleet.zones o
         join fleet.zones n on n.zone_set_id = p_set
                               and exists (select 1 from unnest(n.aliases) a where lower(a) = lower(btrim(o.name)))
         where o.id = p_zone
         having count(*) = 1),
        (select (array_agg(n.id))[1] from fleet.zones o
         join fleet.zones n on n.zone_set_id = p_set and n.lat = o.lat and n.lon = o.lon
         where o.id = p_zone
         having count(*) = 1))
$$;

-- fleet.zone_routes_carry: copy a set's routes into a newer set of the same tenant.
-- Callers: procedures only (fleet.zone_set_publish, fleet.zone_set_auto_publish), under the tenant's zone set lock and
-- with the tenant's rows readable. Security invoker, so no role reaches the tables through it.
-- Parameters: p_from (the set published before, or null), p_to (the new set, its zones in place and no routes).
-- Returns the routes carried and the routes dropped.
-- Invariants: each end goes to the zone of p_to that stands for it (fleet.zone_route_end). A route is carried only
-- when both ends land on two different main zones, with its confidence, counts, learned_at and checkpoints unchanged.
-- A route whose end was removed or made an ordinary zone is dropped until the learning finds it again.
create or replace function fleet.zone_routes_carry(p_from uuid, p_to uuid)
returns table(carried integer, dropped integer)
language plpgsql volatile
security invoker set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
begin
    with m as (
        select r.id as old_id, gen_random_uuid() as new_id, r.tenant_id, o.id as origin_zone, d.id as destination_zone,
               r.confidence, r.trips_seen, r.days_seen, r.vehicles_seen, r.learned_at
        from fleet.zone_routes r
        join fleet.zones o on o.id = fleet.zone_route_end(p_to, r.origin_zone) and o.main
        join fleet.zones d on d.id = fleet.zone_route_end(p_to, r.destination_zone) and d.main
        where r.zone_set_id = p_from and o.id <> d.id
    ), new_routes as (
        insert into fleet.zone_routes(id, tenant_id, zone_set_id, origin_zone, destination_zone, confidence,
                                      trips_seen, days_seen, vehicles_seen, learned_at)
        select m.new_id, m.tenant_id, p_to, m.origin_zone, m.destination_zone, m.confidence, m.trips_seen,
               m.days_seen, m.vehicles_seen, m.learned_at
        from m
    )
    insert into fleet.zone_route_checkpoints(route_id, idx, tenant_id, lat, lon)
    select m.new_id, c.idx, c.tenant_id, c.lat, c.lon
    from m join fleet.zone_route_checkpoints c on c.route_id = m.old_id;
    select count(*) filter (where r.zone_set_id = p_to)::integer,
           (count(*) filter (where r.zone_set_id = p_from) - count(*) filter (where r.zone_set_id = p_to))::integer
    into carried, dropped
    from fleet.zone_routes r where r.zone_set_id in (p_from, p_to);
    return next;
end $$;

-- fleet.zone_routes_auto_publish: the worker publishes the routes its learning found for a tenant.
-- Callers: rada_worker.
-- Parameters: p_tenant; p_zone_set_version, the published version the learning read its zones from; p_routes (at
-- most 100 {origin, destination, confidence 0..1, trips_seen, days_seen, vehicles_seen (whole, 0..1000000),
-- checkpoints: 2..8 {lat, lon} in driving order}; origin and destination are ids of two different main zones of
-- that version, and two routes may share both ends).
-- Returns the published set, its version, whether this call published it, its routes, and the vehicle-days queued
-- for the re-run.
-- Raises: RD400 zone_routes_invalid; RD404 tenant_not_found; RD409 routes_stale (and nothing of the call is kept).
-- Invariants:
--  1. Everything is checked before anything is written, under the tenant's zone set lock (both zone publishes take
--     it), so the version check holds to the commit.
--  2. A learning that read a version older than the newest published one is refused (routes_stale): the zones
--     changed under it and its ends may not be termini any more. The worker learns again from the new version.
--  3. Routes equal to the newest set's, end for end, confidence to 3 places and checkpoint for checkpoint, are not
--     kept: the call returns that set with published false and queues nothing, so a quiet week recomputes nothing.
--     A change of the counts alone is such a week, and the set keeps the counts of the learning that published it.
--  4. Otherwise the new set is the newest one's zones, copied with their keys, and p_routes on them, learned now. It
--     is published at the tenant's previous maximum version plus one, with origin routes and no creator, audited, and
--     announced on the outbox as fleet.zone_set_published with origin routes. The tenant's last 28 operating days are
--     queued for the re-run (trips.rerun_enqueue_days), so its trips are judged again by the new routes.
create or replace function fleet.zone_routes_auto_publish(p_tenant uuid, p_zone_set_version integer, p_routes jsonb)
returns table(zone_set_id uuid, version integer, published boolean, routes integer, requeued integer)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
declare
    v_prev uuid;
    v_prev_version integer;
    v_set uuid;
    v_version integer;
    v_new jsonb;
    v_old jsonb;
    v_requeued integer;
begin
    if jsonb_typeof(p_routes) is distinct from 'array' or jsonb_array_length(p_routes) > 100
       or exists (select 1 from jsonb_array_elements(p_routes) e
                  where jsonb_typeof(e) <> 'object'
                     or jsonb_typeof(e -> 'origin') is distinct from 'string'
                     or not pg_input_is_valid(e ->> 'origin', 'uuid')
                     or jsonb_typeof(e -> 'destination') is distinct from 'string'
                     or not pg_input_is_valid(e ->> 'destination', 'uuid')
                     or not fleet.json_number_between(e -> 'confidence', 0, 1)
                     or not fleet.json_number_between(e -> 'trips_seen', 0, 1000000, true)
                     or not fleet.json_number_between(e -> 'days_seen', 0, 1000000, true)
                     or not fleet.json_number_between(e -> 'vehicles_seen', 0, 1000000, true)
                     or case when jsonb_typeof(e -> 'checkpoints') = 'array'
                             then jsonb_array_length(e -> 'checkpoints') not between 2 and 8 else true end) then
        raise exception 'routes are at most 100 {origin, destination, confidence, trips_seen, days_seen, vehicles_seen, checkpoints}'
            using errcode = 'RD400', hint = 'zone_routes_invalid';
    end if;
    if exists (select 1 from jsonb_array_elements(p_routes) e, jsonb_array_elements(e -> 'checkpoints') c
               where jsonb_typeof(c) <> 'object'
                  or not fleet.json_number_between(c -> 'lat', -90, 90)
                  or not fleet.json_number_between(c -> 'lon', -180, 180)) then
        raise exception 'a checkpoint is {lat, lon}' using errcode = 'RD400', hint = 'zone_routes_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if not exists (select 1 from tenancy.tenants t where t.id = p_tenant and t.status = 'active') then
        raise exception 'no such active tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;

    perform pg_advisory_xact_lock(hashtextextended('fleet.zone_set:' || p_tenant::text, 0));
    select s.id, s.version into v_prev, v_prev_version from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    if v_prev is null or p_zone_set_version is distinct from v_prev_version then
        raise exception 'the zones are at version %, not %; learn again from them', v_prev_version, p_zone_set_version
            using errcode = 'RD409', hint = 'routes_stale';
    end if;
    if exists (select 1 from jsonb_array_elements(p_routes) e
               where (e ->> 'origin')::uuid = (e ->> 'destination')::uuid
                  or not exists (select 1 from fleet.zones z
                                 where z.zone_set_id = v_prev and z.id = (e ->> 'origin')::uuid and z.main)
                  or not exists (select 1 from fleet.zones z
                                 where z.zone_set_id = v_prev and z.id = (e ->> 'destination')::uuid and z.main)) then
        raise exception 'a route runs between two different termini of version %', v_prev_version
            using errcode = 'RD400', hint = 'zone_routes_invalid';
    end if;

    select coalesce(jsonb_agg(q.x order by q.x::text), '[]'::jsonb) into v_new
    from (select jsonb_build_array((e ->> 'origin')::uuid, (e ->> 'destination')::uuid,
                                   round((e ->> 'confidence')::numeric, 3)::numeric(4, 3),
                                   (select jsonb_agg(jsonb_build_array((c ->> 'lat')::double precision,
                                                                       (c ->> 'lon')::double precision) order by k)
                                    from jsonb_array_elements(e -> 'checkpoints') with ordinality p(c, k))) x
          from jsonb_array_elements(p_routes) e) q;
    select coalesce(jsonb_agg(q.x order by q.x::text), '[]'::jsonb) into v_old
    from (select jsonb_build_array(r.origin_zone, r.destination_zone, r.confidence,
                                   (select jsonb_agg(jsonb_build_array(c.lat, c.lon) order by c.idx)
                                    from fleet.zone_route_checkpoints c where c.route_id = r.id)) x
          from fleet.zone_routes r where r.zone_set_id = v_prev) q;
    if v_new = v_old then
        return query select v_prev, v_prev_version, false, jsonb_array_length(v_old), 0;
        return;
    end if;

    select coalesce(max(s.version), 0) + 1 into v_version from fleet.zone_sets s where s.tenant_id = p_tenant;
    insert into fleet.zone_sets(tenant_id, version, status, origin, based_on, created_by, published_at)
    values (p_tenant, v_version, 'published', 'routes', v_prev, null, now())
    returning id into v_set;
    with m as (
        select z.id as old_id, gen_random_uuid() as new_id, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main,
               z.auto_key
        from fleet.zones z where z.zone_set_id = v_prev
    ), new_zones as (
        insert into fleet.zones(id, tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main, auto_key)
        select m.new_id, p_tenant, v_set, m.name, m.aliases, m.lat, m.lon, m.radius_m, m.main, m.auto_key from m
    ), r as (
        select gen_random_uuid() as id, e, o.new_id as origin_zone, d.new_id as destination_zone
        from jsonb_array_elements(p_routes) e
        join m o on o.old_id = (e ->> 'origin')::uuid
        join m d on d.old_id = (e ->> 'destination')::uuid
    ), new_routes as (
        insert into fleet.zone_routes(id, tenant_id, zone_set_id, origin_zone, destination_zone, confidence,
                                      trips_seen, days_seen, vehicles_seen, learned_at)
        select r.id, p_tenant, v_set, r.origin_zone, r.destination_zone, round((r.e ->> 'confidence')::numeric, 3),
               (r.e ->> 'trips_seen')::numeric::integer, (r.e ->> 'days_seen')::numeric::integer,
               (r.e ->> 'vehicles_seen')::numeric::integer, now()
        from r
    )
    insert into fleet.zone_route_checkpoints(route_id, idx, tenant_id, lat, lon)
    select r.id, p.k, p_tenant, (p.c ->> 'lat')::double precision, (p.c ->> 'lon')::double precision
    from r cross join lateral jsonb_array_elements(r.e -> 'checkpoints') with ordinality p(c, k);

    v_requeued := trips.rerun_enqueue_days(28, p_tenant);
    perform audit.record(null, p_tenant, 'fleet.zone_routes_published',
                         jsonb_build_object('zone_set_id', v_set, 'version', v_version, 'from', v_prev_version,
                                            'routes', jsonb_array_length(p_routes), 'requeued', v_requeued));
    perform core.events_append('tenant:' || p_tenant::text, 'fleet.zone_set_published',
                               jsonb_build_object('tenant_id', p_tenant, 'zone_set_id', v_set, 'version', v_version,
                                                  'zones', (select count(*) from fleet.zones z where z.zone_set_id = v_set),
                                                  'origin', 'routes'));
    return query select v_set, v_version, true, jsonb_array_length(p_routes), v_requeued;
end $$;

-- fleet.route_learning_tenants: the tenants the route learning runs for, those with a published zone set.
-- Callers: rada_worker.
-- Parameters: p_after (the keyset, tenant ids above it; null from the start), p_limit 1..1000.
-- Returns each active tenant and its newest published version, by tenant id; the version goes back to
-- fleet.zone_routes_auto_publish.
-- Raises: RD400 limit_invalid.
create or replace function fleet.route_learning_tenants(p_after uuid default null, p_limit integer default 200)
returns table(tenant_id uuid, zone_set_version integer)
language plpgsql stable
security definer set search_path = pg_catalog, fleet
as $$
begin
    if p_limit is null or p_limit not between 1 and 1000 then
        raise exception 'the limit is 1..1000' using errcode = 'RD400', hint = 'limit_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select t.id, (select max(s.version) from fleet.zone_sets s
                      where s.tenant_id = t.id and s.status = 'published')
        from tenancy.tenants t
        where t.status = 'active' and (p_after is null or t.id > p_after)
          and exists (select 1 from fleet.zone_sets s where s.tenant_id = t.id and s.status = 'published')
        order by t.id
        limit p_limit;
end $$;
