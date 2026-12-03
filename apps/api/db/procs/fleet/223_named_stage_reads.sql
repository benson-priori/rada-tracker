-- fleet.named_stage_filter_check: refuse a named stage filter the list cannot honour.
-- Callers: procedures only (named_stages_list, named_stages_count).
-- Parameters: p_filter jsonb object with optional keys status (active or retired), q (1 to 60 characters, any part of
-- the name or of another name, any case), near ({lat, lon}), within_m (50 to 5000, default the staff-set candidate
-- distance; only with near), limit (1 to 500), offset.
-- Raises: RD400 filter_invalid.
create or replace function fleet.named_stage_filter_check(p_filter jsonb)
returns void
language plpgsql immutable
set search_path = pg_catalog, fleet
as $$
begin
    if jsonb_typeof(p_filter) is distinct from 'object'
       or exists (select 1 from jsonb_object_keys(p_filter) k
                  where k not in ('status', 'q', 'near', 'within_m', 'limit', 'offset'))
       or p_filter ? 'status' and coalesce(p_filter ->> 'status', '') not in ('active', 'retired')
       or p_filter ? 'q' and not fleet.json_text_between(p_filter -> 'q', 1, 60)
       or p_filter ? 'near' and not (jsonb_typeof(p_filter -> 'near') = 'object'
                                     and fleet.json_number_between(p_filter #> '{near,lat}', -90, 90)
                                     and fleet.json_number_between(p_filter #> '{near,lon}', -180, 180))
       or p_filter ? 'within_m' and not (p_filter ? 'near'
                                         and fleet.json_number_between(p_filter -> 'within_m', 50, 5000, true))
       or p_filter ? 'limit' and not fleet.json_number_between(p_filter -> 'limit', 1, 500, true) then
        raise exception 'the filter takes status, q, near {lat, lon}, within_m, limit and offset as documented'
            using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    perform core.page_offset(p_filter);
end $$;

-- fleet.named_stages_matching: the stages a checked filter reaches, with their distance from near when given.
-- Callers: procedures only, after fleet.named_stage_filter_check.
create or replace function fleet.named_stages_matching(p_filter jsonb)
returns table(stage fleet.named_stages, distance_m double precision)
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    with f as (
        select p_filter ->> 'status' as status, lower(btrim(p_filter ->> 'q')) as q,
               (p_filter #>> '{near,lat}')::double precision as lat,
               (p_filter #>> '{near,lon}')::double precision as lon,
               coalesce((p_filter ->> 'within_m')::integer,
                        (select s.candidates_within_m from fleet.stage_name_settings s where s.id)) as within_m
    )
    select s, case when f.lat is null then null else fleet.distance_m(f.lat, f.lon, s.lat, s.lon) end
    from fleet.named_stages s, f
    where (f.status is null or s.status = f.status)
      and (f.q is null or strpos(lower(s.name), f.q) > 0
           or exists (select 1 from unnest(s.aliases) a where strpos(lower(a), f.q) > 0))
      and (f.lat is null
           or s.lat between f.lat - f.within_m / 111000.0 and f.lat + f.within_m / 111000.0
              and fleet.distance_m(f.lat, f.lon, s.lat, s.lon) <= f.within_m)
$$;

-- fleet.named_stages_list: one page of the named stages for the office.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_filter (fleet.named_stage_filter_check; limit default 100).
-- Raises: RD403 from identity.assert_staff; RD400 filter_invalid.
-- Invariants: nearest first when near is given, else by name; the id breaks ties, so a page boundary holds. Paged in
-- the database. Read-only: nothing is audited.
create or replace function fleet.named_stages_list(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns setof fleet.named_stage_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    perform fleet.named_stage_filter_check(v_f);
    return query
        select r.*
        from fleet.named_stages_matching(v_f) m
        cross join lateral fleet.named_stage_row(m.stage) r
        order by m.distance_m nulls last, lower((m.stage).name), (m.stage).id
        limit coalesce((v_f ->> 'limit')::integer, 100) offset core.page_offset(v_f);
end $$;

-- fleet.named_stages_count: how many stages the filter reaches; its limit and offset make no difference.
-- Callers: rada_api (staff).
-- Parameters and raises as fleet.named_stages_list.
create or replace function fleet.named_stages_count(p_actor uuid, p_filter jsonb default '{}'::jsonb)
returns bigint
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_f jsonb := coalesce(p_filter, '{}'::jsonb);
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    perform fleet.named_stage_filter_check(v_f);
    return (select count(*) from fleet.named_stages_matching(v_f));
end $$;

-- fleet.named_stage_get: one stage for the office.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_stage.
-- Raises: RD403 from identity.assert_staff; RD404 stage_not_found.
create or replace function fleet.named_stage_get(p_actor uuid, p_stage uuid)
returns fleet.named_stage_t
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_s fleet.named_stages;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    select * into v_s from fleet.named_stages s where s.id = p_stage;
    if v_s.id is null then
        raise exception 'no such stage' using errcode = 'RD404', hint = 'stage_not_found';
    end if;
    return fleet.named_stage_row(v_s);
end $$;

-- fleet.named_stage_history: every version of a stage, newest first.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_stage, p_limit (1 to 200, default 50).
-- Raises: RD403 from identity.assert_staff; RD404 stage_not_found; RD400 filter_invalid.
-- Invariants: an approval names the fleet whose suggestion it was, so staff can see whose name it is.
create or replace function fleet.named_stage_history(p_actor uuid, p_stage uuid, p_limit integer default 50)
returns table(version integer, change text, name text, aliases text[], lat double precision, lon double precision,
              radius_m integer, status text, reason text, suggestion_id uuid, tenant_name text, changed_by_name text,
              changed_at timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    if p_limit is null or p_limit not between 1 and 200 then
        raise exception 'the limit is 1 to 200' using errcode = 'RD400', hint = 'filter_invalid';
    end if;
    if not exists (select 1 from fleet.named_stages s where s.id = p_stage) then
        raise exception 'no such stage' using errcode = 'RD404', hint = 'stage_not_found';
    end if;
    return query
        select v.version, v.change, v.name, v.aliases, v.lat, v.lon, v.radius_m, v.status, v.reason, v.suggestion_id,
               (select t.name from fleet.stage_suggestions g join tenancy.tenants t on t.id = g.tenant_id
                where g.id = v.suggestion_id),
               (select u.name from identity.users u where u.id = v.changed_by), v.changed_at
        from fleet.named_stage_versions v
        where v.stage_id = p_stage
        order by v.version desc
        limit p_limit;
end $$;

-- fleet.stage_candidates_near: the names already known near a point, nearest first: active named stages, then
-- active catalogue stops, at most 20.
-- Callers: procedures only (stage_candidates, staff_stage_candidates).
-- Parameters: p_lat, p_lon, p_within_m.
-- Invariants: a bounding box on latitude cuts the scan before the haversine; the catalogue is a few thousand rows
-- and the named stages fewer, so no spatial index is needed at this size. kind is stage or catalogue; a stage's
-- distance is to its centre, and covers says whether the point is inside its radius.
create or replace function fleet.stage_candidates_near(p_lat double precision, p_lon double precision,
                                                       p_within_m integer)
returns table(kind text, stage_id uuid, catalogue text, stop_id text, name text, aliases text[], lat double precision,
              lon double precision, distance_m integer, covers boolean)
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select c.kind, c.stage_id, c.catalogue, c.stop_id, c.name, c.aliases, c.lat, c.lon, round(c.d)::integer,
           c.d <= c.radius_m
    from (
        select 'stage'::text as kind, s.id as stage_id, s.catalogue, s.stop_id, s.name, s.aliases, s.lat, s.lon,
               s.radius_m, fleet.distance_m(p_lat, p_lon, s.lat, s.lon) as d, 0 as rank
        from fleet.named_stages s
        where s.status = 'active' and s.lat between p_lat - p_within_m / 111000.0 and p_lat + p_within_m / 111000.0
        union all
        select 'catalogue', null, t.catalogue, t.stop_id, t.name, '{}'::text[], t.lat, t.lon, t.radius_m,
               fleet.distance_m(p_lat, p_lon, t.lat, t.lon), 1
        from fleet.stage_stops t
        join fleet.stage_catalogues k on k.key = t.catalogue and k.active
        where t.active and t.lat between p_lat - p_within_m / 111000.0 and p_lat + p_within_m / 111000.0
    ) c
    where c.d <= p_within_m
    order by c.rank, c.d, c.name
    limit 20
$$;

-- fleet.staff_stage_candidates: the names known near a point, for staff placing or reviewing a stage.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue), p_lat, p_lon, p_within_m (50 to 5000, null for the staff-set
-- candidate distance).
-- Raises: RD403 from identity.assert_staff; RD400 place_invalid.
create or replace function fleet.staff_stage_candidates(p_actor uuid, p_lat double precision, p_lon double precision,
                                                        p_within_m integer default null)
returns table(kind text, stage_id uuid, catalogue text, stop_id text, name text, aliases text[], lat double precision,
              lon double precision, distance_m integer, covers boolean)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_within integer := coalesce(p_within_m, (fleet.named_stage_settings()).candidates_within_m);
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    if p_lat is null or p_lon is null or p_lat not between -90 and 90 or p_lon not between -180 and 180
       or v_within not between 50 and 5000 then
        raise exception 'a point and a distance of 50 to 5000 m' using errcode = 'RD400', hint = 'place_invalid';
    end if;
    return query select * from fleet.stage_candidates_near(p_lat, p_lon, v_within);
end $$;

-- fleet.named_stages_active: every active named stage, for the automatic zones' naming.
-- Callers: rada_worker.
-- Invariants: machine path; takes no actor and audits nothing. Platform data, so no tenant context is needed.
create or replace function fleet.named_stages_active()
returns table(id uuid, name text, lat double precision, lon double precision, radius_m integer)
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select s.id, s.name, s.lat, s.lon, s.radius_m from fleet.named_stages s where s.status = 'active' order by s.id
$$;

-- fleet.stage_name_settings_get: the staff-set rules of named stages.
-- Callers: rada_api (staff).
-- Parameters: p_actor (staff with stage_catalogue).
-- Raises: RD403 from identity.assert_staff.
create or replace function fleet.stage_name_settings_get(p_actor uuid)
returns table(candidates_within_m integer, radius_default_m integer, updated_at timestamptz, updated_by_name text)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    return query
        select s.candidates_within_m, s.radius_default_m, s.updated_at,
               (select u.name from identity.users u where u.id = s.updated_by)
        from fleet.stage_name_settings s where s.id;
end $$;

-- fleet.stage_name_settings_set: staff set the rules of named stages.
-- Callers: rada_api (staff with platform_settings).
-- Parameters: p_actor, p_candidates_within_m (50 to 2000: how far the suggest and review forms look for names),
-- p_radius_default_m (20 to 500: a new stage's radius when none is given).
-- Raises: RD403 from identity.assert_staff; RD400 settings_invalid.
-- Invariants: both values are required, null is refused; audited with the old and new values. The same values
-- again change nothing and are not audited.
create or replace function fleet.stage_name_settings_set(p_actor uuid, p_candidates_within_m integer,
                                                         p_radius_default_m integer)
returns void
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_old fleet.stage_name_settings;
begin
    perform identity.assert_staff(p_actor, 'platform_settings');
    if p_candidates_within_m is null or p_candidates_within_m not between 50 and 2000
       or p_radius_default_m is null or p_radius_default_m not between 20 and 500 then
        raise exception 'the candidate distance is 50 to 2000 m and the default radius 20 to 500 m'
            using errcode = 'RD400', hint = 'settings_invalid';
    end if;
    select * into v_old from fleet.stage_name_settings s where s.id for update;
    if v_old.candidates_within_m = p_candidates_within_m and v_old.radius_default_m = p_radius_default_m then
        return;
    end if;
    update fleet.stage_name_settings s
    set candidates_within_m = p_candidates_within_m, radius_default_m = p_radius_default_m, updated_by = p_actor,
        updated_at = now()
    where s.id;
    perform audit.record(p_actor, null, 'fleet.stage_name_settings_set',
                         jsonb_build_object('old', jsonb_build_object('candidates_within_m', v_old.candidates_within_m,
                                                                      'radius_default_m', v_old.radius_default_m),
                                            'new', jsonb_build_object('candidates_within_m', p_candidates_within_m,
                                                                      'radius_default_m', p_radius_default_m)));
end $$;
