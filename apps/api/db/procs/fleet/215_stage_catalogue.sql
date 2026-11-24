-- fleet.stage_catalogue_load: staff load or reload a public stage catalogue, the seed the automatic zones start from.
-- Callers: rada_api (radactl, staff with stage_catalogue).
-- Parameters: p_actor; p_key (1 to 40 of a-z, 0-9 and -); p_meta ({title 1..120, licence 1..40, attribution
-- 1..500, source_url at most 300 or null, data_date YYYY-MM-DD or null, active true or false, default true});
-- p_stages (1 to 6,000 {id, name 1..200, lat, lon, radius_m 15..150}); p_routes (at most 1,000 {id, name 1..200,
-- short_name at most 40 or null, direction_id 0, 1 or null, headsign at most 200 or null, stages: 2 to 300 ids of
-- this load's stages}, at most 100,000 stage references in all). An id is 1 to 40 printable ASCII characters with no
-- space.
-- Returns the stages and routes now active in the catalogue, and the rows this load made inactive.
-- Raises: RD403 from identity.assert_staff; RD400 catalogue_invalid, stages_invalid, routes_invalid.
-- Invariants: the whole load is checked before anything is written, so a bad file changes nothing. A stage or route
-- missing from a reload goes inactive and is never deleted: a tenant's automatic zone may still name it, and a later
-- load may bring it back. Names are stored trimmed. Audited with the counts, never the rows.
create or replace function fleet.stage_catalogue_load(p_actor uuid, p_key text, p_meta jsonb, p_stages jsonb,
                                                      p_routes jsonb)
returns table(stages integer, routes integer, retired integer)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_stops integer;
    v_routes integer;
    v_off integer;
begin
    perform identity.assert_staff(p_actor, 'stage_catalogue');
    if p_key is null or p_key !~ '^[a-z0-9-]{1,40}$' or jsonb_typeof(p_meta) is distinct from 'object'
       or not fleet.json_text_between(p_meta -> 'title', 1, 120)
       or not fleet.json_text_between(p_meta -> 'licence', 1, 40)
       or not fleet.json_text_between(p_meta -> 'attribution', 1, 500)
       or coalesce(jsonb_typeof(p_meta -> 'source_url'), 'null') <> 'null'
          and not fleet.json_text_between(p_meta -> 'source_url', 1, 300)
       or coalesce(jsonb_typeof(p_meta -> 'data_date'), 'null') <> 'null'
          and not (jsonb_typeof(p_meta -> 'data_date') = 'string'
                   and (p_meta ->> 'data_date') ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
                   and pg_input_is_valid(p_meta ->> 'data_date', 'date'))
       or coalesce(jsonb_typeof(p_meta -> 'active'), 'null') not in ('null', 'boolean') then
        raise exception 'the key and {title, licence, attribution, source_url, data_date, active} are required as documented'
            using errcode = 'RD400', hint = 'catalogue_invalid';
    end if;
    if jsonb_typeof(p_stages) is distinct from 'array' or jsonb_array_length(p_stages) not between 1 and 6000
       or exists (select 1 from jsonb_array_elements(p_stages) e
                  where jsonb_typeof(e) <> 'object'
                     or jsonb_typeof(e -> 'id') is distinct from 'string' or (e ->> 'id') !~ '^[!-~]{1,40}$'
                     or not fleet.json_text_between(e -> 'name', 1, 200)
                     or not fleet.json_number_between(e -> 'lat', -90, 90)
                     or not fleet.json_number_between(e -> 'lon', -180, 180)
                     or fleet.json_number_between(e -> 'lat', 0, 0) and fleet.json_number_between(e -> 'lon', 0, 0)
                     or not fleet.json_number_between(e -> 'radius_m', 15, 150, true))
       or (select count(distinct e ->> 'id') from jsonb_array_elements(p_stages) e) <> jsonb_array_length(p_stages) then
        raise exception 'stages are 1 to 6000 {id, name, lat, lon, radius_m 15..150} with unique ids'
            using errcode = 'RD400', hint = 'stages_invalid';
    end if;
    if jsonb_typeof(p_routes) is distinct from 'array' or jsonb_array_length(p_routes) > 1000
       or exists (select 1 from jsonb_array_elements(p_routes) e
                  where jsonb_typeof(e) <> 'object'
                     or jsonb_typeof(e -> 'id') is distinct from 'string' or (e ->> 'id') !~ '^[!-~]{1,40}$'
                     or not fleet.json_text_between(e -> 'name', 1, 200)
                     or coalesce(e ->> 'short_name', '') <> '' and not fleet.json_text_between(e -> 'short_name', 1, 40)
                     or coalesce(jsonb_typeof(e -> 'direction_id'), 'null') <> 'null'
                        and not fleet.json_number_between(e -> 'direction_id', 0, 1, true)
                     or coalesce(e ->> 'headsign', '') <> '' and not fleet.json_text_between(e -> 'headsign', 1, 200)
                     or case when jsonb_typeof(e -> 'stages') = 'array'
                             then jsonb_array_length(e -> 'stages') not between 2 and 300 else true end)
       or (select count(distinct e ->> 'id') from jsonb_array_elements(p_routes) e) <> jsonb_array_length(p_routes) then
        raise exception 'routes are at most 1000 {id, name, short_name, direction_id, headsign, stages} with unique ids'
            using errcode = 'RD400', hint = 'routes_invalid';
    end if;
    if (select count(*) from jsonb_array_elements(p_routes) e, jsonb_array_elements(e -> 'stages') s) > 100000
       or exists (select 1
                  from jsonb_array_elements(p_routes) e
                  cross join jsonb_array_elements(e -> 'stages') s
                  left join jsonb_array_elements(p_stages) t on t ->> 'id' = s #>> '{}'
                  where jsonb_typeof(s) <> 'string' or t is null) then
        raise exception 'routes name only this load''s stages, at most 100000 references in all'
            using errcode = 'RD400', hint = 'routes_invalid';
    end if;

    insert into fleet.stage_catalogues as c(key, title, licence, attribution, source_url, data_date, active,
                                            updated_by, updated_at)
    values (p_key, btrim(p_meta ->> 'title'), btrim(p_meta ->> 'licence'), btrim(p_meta ->> 'attribution'),
            coalesce(btrim(p_meta ->> 'source_url'), ''), (p_meta ->> 'data_date')::date,
            coalesce((p_meta ->> 'active')::boolean, true), p_actor, now())
    on conflict (key) do update
        set title = excluded.title, licence = excluded.licence, attribution = excluded.attribution,
            source_url = excluded.source_url, data_date = excluded.data_date, active = excluded.active,
            updated_by = excluded.updated_by, updated_at = excluded.updated_at;

    insert into fleet.stage_stops as s(catalogue, stop_id, name, lat, lon, radius_m, active, updated_at)
    select p_key, e ->> 'id', btrim(e ->> 'name'), (e ->> 'lat')::double precision, (e ->> 'lon')::double precision,
           (e ->> 'radius_m')::numeric::integer, true, now()
    from jsonb_array_elements(p_stages) e
    on conflict (catalogue, stop_id) do update
        set name = excluded.name, lat = excluded.lat, lon = excluded.lon, radius_m = excluded.radius_m,
            active = true, updated_at = excluded.updated_at
        where (s.name, s.lat, s.lon, s.radius_m, s.active)
              is distinct from (excluded.name, excluded.lat, excluded.lon, excluded.radius_m, true);
    update fleet.stage_stops s set active = false, updated_at = now()
    where s.catalogue = p_key and s.active
      and not exists (select 1 from jsonb_array_elements(p_stages) e where e ->> 'id' = s.stop_id);
    get diagnostics v_off = row_count;

    insert into fleet.stage_routes as r(catalogue, route_id, name, short_name, direction_id, headsign, stops, active,
                                        updated_at)
    select p_key, e ->> 'id', btrim(e ->> 'name'), nullif(btrim(coalesce(e ->> 'short_name', '')), ''),
           (e ->> 'direction_id')::numeric::smallint, nullif(btrim(coalesce(e ->> 'headsign', '')), ''),
           array(select x from jsonb_array_elements_text(e -> 'stages') with ordinality t(x, o) order by o),
           true, now()
    from jsonb_array_elements(p_routes) e
    on conflict (catalogue, route_id) do update
        set name = excluded.name, short_name = excluded.short_name, direction_id = excluded.direction_id,
            headsign = excluded.headsign, stops = excluded.stops, active = true, updated_at = excluded.updated_at
        where (r.name, r.short_name, r.direction_id, r.headsign, r.stops, r.active)
              is distinct from (excluded.name, excluded.short_name, excluded.direction_id, excluded.headsign,
                                excluded.stops, true);
    update fleet.stage_routes r set active = false, updated_at = now()
    where r.catalogue = p_key and r.active
      and not exists (select 1 from jsonb_array_elements(p_routes) e where e ->> 'id' = r.route_id);
    get diagnostics retired = row_count;
    retired := retired + v_off;

    select count(*)::integer into v_stops from fleet.stage_stops s where s.catalogue = p_key and s.active;
    select count(*)::integer into v_routes from fleet.stage_routes r where r.catalogue = p_key and r.active;
    stages := v_stops;
    routes := v_routes;
    perform audit.record(p_actor, null, 'fleet.stage_catalogue_loaded',
                         jsonb_build_object('key', p_key, 'stages', stages, 'routes', routes, 'retired', retired,
                                            'active', coalesce((p_meta ->> 'active')::boolean, true)));
    return next;
end $$;

-- fleet.stage_catalogues_list: every stage catalogue, active ones first, newest load first.
-- Callers: rada_api (staff with stage_catalogue), rada_worker (the automatic zones read the active one).
-- Parameters: none.
-- Raises: nothing. The catalogue is public data, so the read needs no actor.
create or replace function fleet.stage_catalogues_list()
returns table(key text, title text, licence text, attribution text, source_url text, data_date date,
              active boolean, updated_at timestamptz)
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select c.key, c.title, c.licence, c.attribution, c.source_url, c.data_date, c.active, c.updated_at
    from fleet.stage_catalogues c
    order by c.active desc, c.updated_at desc, c.key
$$;

-- fleet.stage_stops_list: the active stages of one catalogue, by id.
-- Callers: rada_worker.
-- Parameters: p_catalogue (a key; an unknown key reads no rows).
-- Raises: nothing.
create or replace function fleet.stage_stops_list(p_catalogue text)
returns table(stop_id text, name text, lat double precision, lon double precision, radius_m integer)
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select s.stop_id, s.name, s.lat, s.lon, s.radius_m
    from fleet.stage_stops s
    where s.catalogue = p_catalogue and s.active
    order by s.stop_id collate "C"
$$;

-- fleet.stage_routes_list: the active routes of one catalogue, by id, each with its stage ids in order. A route
-- may still name a stage a later reload made inactive; the reader drops such ids.
-- Callers: rada_worker.
-- Parameters: p_catalogue (a key; an unknown key reads no rows).
-- Raises: nothing.
create or replace function fleet.stage_routes_list(p_catalogue text)
returns table(route_id text, name text, short_name text, direction_id smallint, headsign text, stops text[])
language sql stable
security definer set search_path = pg_catalog, fleet
as $$
    select r.route_id, r.name, r.short_name, r.direction_id, r.headsign, r.stops
    from fleet.stage_routes r
    where r.catalogue = p_catalogue and r.active
    order by r.route_id collate "C"
$$;
