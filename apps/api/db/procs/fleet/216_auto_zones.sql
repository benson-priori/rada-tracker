-- fleet.night_spot_meets: whether a circle meets a place where one of the tenant's vehicles sleeps.
-- Callers: procedures only (fleet.auto_zones_fill, fleet.zone_publish_one), with the tenant's rows readable.
-- Security invoker, so no role reaches the table through it.
-- Parameters: p_tenant, p_lat, p_lon, p_radius_m.
-- Raises: nothing.
create or replace function fleet.night_spot_meets(p_tenant uuid, p_lat double precision, p_lon double precision,
                                                  p_radius_m integer)
returns boolean
language sql stable
security invoker set search_path = pg_catalog, fleet
as $$
    select exists (select 1 from fleet.auto_night_spots n
                   where n.tenant_id = p_tenant
                     and fleet.distance_m(n.lat, n.lon, p_lat, p_lon) <= p_radius_m + n.radius_m)
$$;

-- fleet.auto_zones_fill: add a tenant's automatic zones to a zone set that holds only its manual ones.
-- Callers: procedures only (fleet.zone_set_publish, fleet.zone_set_auto_publish), under the tenant's zone set lock
-- and with the tenant's rows readable. Security invoker, so it runs as its definer caller under the RLS context that
-- caller set, and no role can reach the tables through it.
-- Parameters: p_tenant, p_set (a set of p_tenant whose zones all have a null auto_key).
-- Returns the set's zones and main zones after the fill, the automatic termini published as ordinary zones because
-- a vehicle sleeps there (demoted), and the automatic zones left out to keep the set within 200 (capped).
-- Raises: nothing.
-- Invariants:
--  1. The owner wins. Every zone the owner edited goes in with the owner's values. A layer zone goes in only when the
--     owner never removed or edited its key, and its centre lies inside no removed or edited footprint and no manual
--     zone, so an automatic zone never doubles one the owner drew.
--  2. Layer zones fill what is left of 200, termini first, then the most recently seen, then by key; the owner is
--     never refused room because of the layer.
--  3. A layer name a zone of the set already goes by, in any case, takes " 2", " 3" and so on, cut to fit 60 characters. An owner's
--     name is never changed.
--  4. A layer terminus whose circle meets one of the tenant's night spots goes in as an ordinary zone of kind
--     night: a trip must never end as done where the vehicle parks for the night. A terminus the owner set is never
--     demoted.
--  5. A zone's kind (0062) comes from the layer; a zone the owner edited takes the kind of the key it overrides,
--     because the owner names and moves a zone but does not say what it is (Rada classifies places itself); one that
--     is not main where the layer has a terminus and a vehicle sleeps is a night spot still.
create or replace function fleet.auto_zones_fill(p_tenant uuid, p_set uuid)
returns table(zones integer, main integer, demoted integer, capped integer)
language plpgsql volatile
security invoker set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
declare
    v_room integer;
    v_r record;
    v_name text;
    v_n integer;
    v_main boolean;
begin
    demoted := 0;
    capped := 0;
    insert into fleet.zones(tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main, auto_key, kind)
    select p_tenant, p_set, o.name, o.aliases, o.lat, o.lon, o.radius_m, o.main, o.auto_key,
           coalesce((select case when a.main and not o.main
                                     and fleet.night_spot_meets(p_tenant, o.lat, o.lon, o.radius_m)
                                then 'night' else a.kind end
                     from fleet.auto_zones a
                     where a.tenant_id = o.tenant_id and a.auto_key = o.auto_key),
                    case when o.main then 'terminus' else 'stage' end)
    from fleet.zone_overrides o
    where o.tenant_id = p_tenant and o.kind = 'edited';
    select 200 - count(*)::integer into v_room from fleet.zones z where z.zone_set_id = p_set;

    for v_r in
        select a.auto_key, a.name, a.lat, a.lon, a.radius_m, a.main, a.kind
        from fleet.auto_zones a
        where a.tenant_id = p_tenant and a.retired_at is null
          and not exists (select 1 from fleet.zone_overrides o
                          where o.tenant_id = p_tenant
                            and (o.auto_key = a.auto_key
                                 or fleet.distance_m(o.lat, o.lon, a.lat, a.lon) <= o.radius_m))
          and not exists (select 1 from fleet.zones z
                          where z.zone_set_id = p_set and z.auto_key is null
                            and fleet.distance_m(z.lat, z.lon, a.lat, a.lon) <= z.radius_m)
        order by a.main desc, a.last_seen desc, a.auto_key collate "C"
    loop
        if v_room <= 0 then
            capped := capped + 1;
            continue;
        end if;
        v_name := btrim(v_r.name);
        v_n := 1;
        while exists (select 1 from fleet.zones z
                      where z.zone_set_id = p_set
                        and (lower(btrim(z.name)) = lower(v_name)
                             or exists (select 1 from unnest(z.aliases) n where lower(n) = lower(v_name)))) loop
            v_n := v_n + 1;
            v_name := rtrim(left(btrim(v_r.name), 60 - char_length(' ' || v_n::text))) || ' ' || v_n::text;
        end loop;
        v_main := v_r.main and not fleet.night_spot_meets(p_tenant, v_r.lat, v_r.lon, v_r.radius_m);
        if v_r.main and not v_main then
            demoted := demoted + 1;
        end if;
        insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m, main, auto_key, kind)
        values (p_tenant, p_set, v_name, v_r.lat, v_r.lon, v_r.radius_m, v_main, v_r.auto_key,
                case when v_r.main and not v_main then 'night' else v_r.kind end);
        v_room := v_room - 1;
    end loop;

    select count(*)::integer, (count(*) filter (where z.main))::integer into zones, main
    from fleet.zones z where z.zone_set_id = p_set;
    return next;
end $$;

-- fleet.auto_zone_sources: every device link of a tenant's active vehicles, for the worker to read positions from.
-- Callers: rada_worker.
-- Parameters: p_tenant.
-- Returns one row per link, back-dated links included, by vehicle then start; until is null while the link is open.
-- Raises: nothing; an inactive or unknown tenant reads no rows.
create or replace function fleet.auto_zone_sources(p_tenant uuid)
returns table(vehicle_id uuid, imei text, from_at timestamptz, until timestamptz)
language plpgsql stable
security definer set search_path = pg_catalog, fleet
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select d.vehicle_id, d.imei, d.effective_from, d.effective_to
        from fleet.vehicle_devices d
        join fleet.vehicles v on v.id = d.vehicle_id
        join tenancy.tenants t on t.id = v.tenant_id
        where v.tenant_id = p_tenant and v.status = 'active' and t.status = 'active'
        order by d.vehicle_id, d.effective_from;
end $$;

-- fleet.auto_zones_list: a tenant's automatic layer as the worker last wrote it, without retired keys.
-- Callers: rada_worker.
-- Parameters: p_tenant.
-- Returns each key, when it was last seen, what the owner did there (the override of the key itself, else that of the
-- nearest removed or edited footprint holding its centre, else null) and the name it was last published with, so a
-- rebuild can keep a name it made up itself, such as a night spot's number.
-- Raises: nothing.
drop function if exists fleet.auto_zones_list(uuid);
create or replace function fleet.auto_zones_list(p_tenant uuid)
returns table(auto_key text, override text, last_seen timestamptz, name text)
language plpgsql stable
security definer set search_path = pg_catalog, fleet
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select a.auto_key,
               coalesce((select o.kind from fleet.zone_overrides o
                         where o.tenant_id = a.tenant_id and o.auto_key = a.auto_key),
                        (select o.kind from fleet.zone_overrides o
                         where o.tenant_id = a.tenant_id
                           and fleet.distance_m(o.lat, o.lon, a.lat, a.lon) <= o.radius_m
                         order by fleet.distance_m(o.lat, o.lon, a.lat, a.lon), o.auto_key collate "C"
                         limit 1)),
               a.last_seen,
               a.name
        from fleet.auto_zones a
        where a.tenant_id = p_tenant and a.retired_at is null
        order by a.auto_key collate "C";
end $$;

-- fleet.zone_set_auto_publish: the worker records what it learned of a tenant's zones and publishes the result.
-- Callers: rada_worker.
-- Parameters: p_tenant; p_zones (at most 200 {key, name 1..60, lat, lon, radius_m 20..20000, main, kind: one of
-- terminus, stage, night, garage, car_wash and fuel, absent means terminus for a main zone and stage otherwise},
-- unique keys;
-- a key is stop:<catalogue>:<stop id>, naming an active stage of an active catalogue, or cell:<n>:<lat>:<lon>);
-- p_retire (at most 1,000 keys no longer seen, none of them in p_zones); p_night (at most 500 {vehicle_id, spots:
-- at most 5 {lat, lon, radius_m 20..2000}}, unique vehicles of p_tenant).
-- Returns the published set, its version, whether this call published it, and its zones, main zones and demoted
-- termini (fleet.auto_zones_fill).
-- Raises: RD400 zones_invalid, night_invalid; RD404 tenant_not_found, vehicle_not_found; RD409 zone_set_empty,
-- main_zone_required (and nothing of the call is kept).
-- Invariants:
--  1. Everything is checked before anything is written. Then, under the tenant's zone set lock (the owner's publish
--     takes it too), each p_zones key is seen now (a retired key comes back with a new first_seen), each p_retire key
--     is retired, and each p_night vehicle's spots are replaced (an empty list clears them).
--  1a. A key seen again with its centre less than a third of its new radius from the centre it has keeps that centre,
--     so a zone does not drift a few metres with each rebuild and a vehicle standing on its edge does not fall out of
--     it; a key that moves further, or comes back after it was retired, takes its new centre.
--  2. The new set is the newest published set's manual zones, filled by fleet.auto_zones_fill; it is published at
--     the tenant's previous maximum version plus one, with origin auto and no creator.
--  3. A set equal to the newest published one, zone for zone (its kinds included, so a place learned to be a
--     garage republishes), is not kept: the call returns that set with published
--     false, keeping only the layer's stamps, so a quiet day publishes nothing and the engine recomputes nothing.
--  4. A set that is kept is audited and announced on the outbox as fleet.zone_set_published with origin auto.
--  5. The newest published set's learned routes are carried onto the new set where both ends still stand for two
--     termini (fleet.zone_routes_carry), so the zones changing does not lose them; a set not kept takes its copies away.
create or replace function fleet.zone_set_auto_publish(p_tenant uuid, p_zones jsonb, p_retire text[], p_night jsonb)
returns table(zone_set_id uuid, version integer, published boolean, zones integer, main integer, demoted integer)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
declare
    v_key constant text := '^(stop:[a-z0-9-]{1,40}:[!-~]{1,40}|cell:[0-9]{1,7}:-?[0-9]{1,9}:-?[0-9]{1,10})$';
    v_retire text[] := coalesce(p_retire, '{}');
    v_prev uuid;
    v_set uuid;
    v_version integer;
    v_fill record;
    v_retired integer;
    v_carry record;
begin
    if jsonb_typeof(p_zones) is distinct from 'array' or jsonb_array_length(p_zones) > 200
       or exists (select 1 from jsonb_array_elements(p_zones) e
                  where jsonb_typeof(e) <> 'object'
                     or jsonb_typeof(e -> 'key') is distinct from 'string' or (e ->> 'key') !~ v_key
                     or not fleet.json_text_between(e -> 'name', 1, 60)
                     or not fleet.json_number_between(e -> 'lat', -90, 90)
                     or not fleet.json_number_between(e -> 'lon', -180, 180)
                     or not fleet.json_number_between(e -> 'radius_m', 20, 20000, true)
                     or jsonb_typeof(e -> 'main') is distinct from 'boolean'
                     or (e ? 'kind' and (e ->> 'kind') not in ('terminus', 'stage', 'night', 'garage',
                                                               'car_wash', 'fuel')))
       or (select count(distinct e ->> 'key') from jsonb_array_elements(p_zones) e) <> jsonb_array_length(p_zones)
       or cardinality(v_retire) > 1000
       or exists (select 1 from unnest(v_retire) k where k is null or k !~ v_key)
       or exists (select 1 from jsonb_array_elements(p_zones) e where (e ->> 'key') = any(v_retire)) then
        raise exception 'zones are at most 200 {key, name, lat, lon, radius_m, main, kind} with unique keys, '
                        'a known kind and none retired'
            using errcode = 'RD400', hint = 'zones_invalid';
    end if;
    if exists (select 1 from jsonb_array_elements(p_zones) e
               where (e ->> 'key') like 'stop:%'
                 and not exists (select 1 from fleet.stage_stops s
                                 join fleet.stage_catalogues c on c.key = s.catalogue
                                 where s.catalogue = split_part(e ->> 'key', ':', 2)
                                   and s.stop_id = substr(e ->> 'key', char_length(split_part(e ->> 'key', ':', 2)) + 7)
                                   and s.active and c.active)) then
        raise exception 'a stop key names no active stage of an active catalogue'
            using errcode = 'RD400', hint = 'zones_invalid';
    end if;
    if jsonb_typeof(p_night) is distinct from 'array' or jsonb_array_length(p_night) > 500
       or exists (select 1 from jsonb_array_elements(p_night) e
                  where jsonb_typeof(e) <> 'object'
                     or jsonb_typeof(e -> 'vehicle_id') is distinct from 'string'
                     or not pg_input_is_valid(e ->> 'vehicle_id', 'uuid')
                     or case when jsonb_typeof(e -> 'spots') = 'array'
                             then jsonb_array_length(e -> 'spots') > 5 else true end) then
        raise exception 'night is at most 500 {vehicle_id, spots} with at most 5 spots each'
            using errcode = 'RD400', hint = 'night_invalid';
    end if;
    if exists (select 1 from jsonb_array_elements(p_night) e, jsonb_array_elements(e -> 'spots') s
               where jsonb_typeof(s) <> 'object'
                  or not fleet.json_number_between(s -> 'lat', -90, 90)
                  or not fleet.json_number_between(s -> 'lon', -180, 180)
                  or not fleet.json_number_between(s -> 'radius_m', 20, 2000, true))
       or (select count(distinct (e ->> 'vehicle_id')::uuid) from jsonb_array_elements(p_night) e)
          <> jsonb_array_length(p_night) then
        raise exception 'a spot is {lat, lon, radius_m 20..2000}, and a vehicle is listed once'
            using errcode = 'RD400', hint = 'night_invalid';
    end if;
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    if not exists (select 1 from tenancy.tenants t where t.id = p_tenant and t.status = 'active') then
        raise exception 'no such active tenant' using errcode = 'RD404', hint = 'tenant_not_found';
    end if;
    if exists (select 1 from jsonb_array_elements(p_night) e
               where not exists (select 1 from fleet.vehicles v
                                 where v.id = (e ->> 'vehicle_id')::uuid and v.tenant_id = p_tenant)) then
        raise exception 'a night spot names a vehicle of another tenant or none'
            using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;

    perform pg_advisory_xact_lock(hashtextextended('fleet.zone_set:' || p_tenant::text, 0));
    insert into fleet.auto_zones as a(tenant_id, auto_key, name, lat, lon, radius_m, main, kind, first_seen,
                                      last_seen)
    select p_tenant, e ->> 'key', btrim(e ->> 'name'), (e ->> 'lat')::double precision,
           (e ->> 'lon')::double precision, (e ->> 'radius_m')::numeric::integer, (e ->> 'main')::boolean,
           coalesce(e ->> 'kind', case when (e ->> 'main')::boolean then 'terminus' else 'stage' end), now(), now()
    from jsonb_array_elements(p_zones) e
    on conflict (tenant_id, auto_key) do update
        set name = excluded.name,
            lat = case when a.retired_at is null
                            and fleet.distance_m(a.lat, a.lon, excluded.lat, excluded.lon) < excluded.radius_m / 3.0
                       then a.lat else excluded.lat end,
            lon = case when a.retired_at is null
                            and fleet.distance_m(a.lat, a.lon, excluded.lat, excluded.lon) < excluded.radius_m / 3.0
                       then a.lon else excluded.lon end,
            radius_m = excluded.radius_m,
            main = excluded.main, kind = excluded.kind, last_seen = now(),
            first_seen = case when a.retired_at is null then a.first_seen else now() end, retired_at = null;
    update fleet.auto_zones a set retired_at = now()
    where a.tenant_id = p_tenant and a.auto_key = any(v_retire) and a.retired_at is null;
    get diagnostics v_retired = row_count;
    delete from fleet.auto_night_spots n
    where n.vehicle_id in (select (e ->> 'vehicle_id')::uuid from jsonb_array_elements(p_night) e);
    insert into fleet.auto_night_spots(vehicle_id, idx, tenant_id, lat, lon, radius_m)
    select (e ->> 'vehicle_id')::uuid, s.o, p_tenant, (s.v ->> 'lat')::double precision,
           (s.v ->> 'lon')::double precision, (s.v ->> 'radius_m')::numeric::integer
    from jsonb_array_elements(p_night) e, jsonb_array_elements(e -> 'spots') with ordinality s(v, o);

    select s.id into v_prev from fleet.zone_sets s
    where s.tenant_id = p_tenant and s.status = 'published' order by s.version desc limit 1;
    select coalesce(max(s.version), 0) + 1 into v_version from fleet.zone_sets s where s.tenant_id = p_tenant;
    insert into fleet.zone_sets(tenant_id, version, status, origin, based_on, created_by, published_at)
    values (p_tenant, v_version, 'published', 'auto', v_prev, null, now())
    returning id into v_set;
    insert into fleet.zones(tenant_id, zone_set_id, name, aliases, lat, lon, radius_m, main, kind)
    select p_tenant, v_set, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.kind
    from fleet.zones z where z.zone_set_id = v_prev and z.auto_key is null;
    select * into v_fill from fleet.auto_zones_fill(p_tenant, v_set);
    if v_fill.zones = 0 then
        raise exception 'nothing was learned and nothing was drawn' using errcode = 'RD409', hint = 'zone_set_empty';
    end if;
    if v_fill.main = 0 then
        raise exception 'no terminus was learned or drawn' using errcode = 'RD409', hint = 'main_zone_required';
    end if;
    select * into v_carry from fleet.zone_routes_carry(v_prev, v_set);

    if v_prev is not null and not exists (
           (select z.auto_key, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.kind
            from fleet.zones z where z.zone_set_id = v_set
            except all
            select z.auto_key, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.kind
            from fleet.zones z where z.zone_set_id = v_prev)
           union all
           (select z.auto_key, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.kind
            from fleet.zones z where z.zone_set_id = v_prev
            except all
            select z.auto_key, z.name, z.aliases, z.lat, z.lon, z.radius_m, z.main, z.kind
            from fleet.zones z where z.zone_set_id = v_set)) then
        delete from fleet.zone_sets s where s.id = v_set;
        select s.id, s.version into zone_set_id, version from fleet.zone_sets s where s.id = v_prev;
        published := false;
    else
        zone_set_id := v_set;
        version := v_version;
        published := true;
        perform audit.record(null, p_tenant, 'fleet.zone_set_auto_published',
                             jsonb_build_object('zone_set_id', v_set, 'version', v_version, 'zones', v_fill.zones,
                                                'main', v_fill.main, 'demoted', v_fill.demoted,
                                                'capped', v_fill.capped, 'retired', v_retired,
                                                'routes', v_carry.carried, 'routes_dropped', v_carry.dropped));
        perform core.events_append('tenant:' || p_tenant::text, 'fleet.zone_set_published',
                                   jsonb_build_object('tenant_id', p_tenant, 'zone_set_id', v_set,
                                                      'version', v_version, 'zones', v_fill.zones, 'origin', 'auto'));
    end if;
    zones := v_fill.zones;
    main := v_fill.main;
    demoted := v_fill.demoted;
    return next;
end $$;

-- fleet.zone_set_auto_preview: the set fleet.zone_set_auto_publish would leave the engine with, thrown away at once.
-- Callers: rada_worker.
-- Parameters: as fleet.zone_set_auto_publish.
-- Returns the set as fleet.zone_set_for_engine would read it after that publish (the version it would carry, its zones
-- and its routes), whether the publish would change the set, and the termini it would demote.
-- Raises: whatever fleet.zone_set_auto_publish raises, so a set it would refuse is refused here too. RD001
-- preview_undone stays inside this procedure; the code cannot end in 000, which would catch the publish's refusals too.
-- Invariants:
--  1. It is that publish, run in a block that is then undone, so the set obeys every rule of the publish (the owner's
--     zones and overrides, night spots, routes, the cap) with no second copy of them to drift apart.
--  2. Nothing is kept: no zone set, layer row, night spot, audit row or event, and the tenant's zone set lock goes with
--     the block.
create or replace function fleet.zone_set_auto_preview(p_tenant uuid, p_zones jsonb, p_retire text[], p_night jsonb)
returns table(version integer, zones jsonb, routes jsonb, changed boolean, demoted integer)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
#variable_conflict use_column
declare
    v_done record;
    v_set record;
begin
    perform set_config('app.bypass_rls', 'on', true);
    begin
        select * into v_done from fleet.zone_set_auto_publish(p_tenant, p_zones, p_retire, p_night);
        select * into v_set from fleet.zone_set_for_engine(p_tenant);
        raise exception 'a preview is never kept' using errcode = 'RD001', hint = 'preview_undone';
    exception when sqlstate 'RD001' then
        version := v_set.version;
        zones := v_set.zones;
        routes := v_set.routes;
        changed := v_done.published;
        demoted := v_done.demoted;
    end;
    return next;
end $$;
