-- fleet.learned_place_observe: count a closed trip's turn-back or long-stop point at its learned place.
-- Callers: rada_worker (the trips.trip_closed consumer: reason turned_back is a turn, long_stop a stop, with an end
-- point).
-- Parameters: p_tenant, p_vehicle, p_trip (the closed trip), p_kind (turn or stop), p_cell_size, p_cell_lat,
-- p_cell_lon (the adapters' cell of the point), p_lat, p_lon (the point), p_at (when the trip ended), p_name (the
-- geocoder's name for the cell, or null).
-- Raises: RD400 kind_invalid, cell_invalid, point_invalid, name_invalid; RD404 trip_not_found.
-- Invariants: only a trip of the tenant and the vehicle that closed with the kind's reason (turned_back for a turn,
-- long_stop for a stop) is counted, so a consumer's wrong mapping cannot turn an arrival into a place. Idempotent on
-- p_trip: the visit row is keyed by the trip, so a redelivered event returns the trip's place with is_new false and
-- changes nothing, and two deliveries of one trip take turns on that key; the one that loses counts nothing and
-- removes a place it alone created. A new place is a candidate with one visit, named p_name by the geocoder or
-- unnamed. A known place gains a visit, moves its mean point and its first and last seen, and keeps its status; a
-- geocoder name only fills a place that has none, so an owner's name is never replaced. The point must lie in the
-- cell to a micro-degree, so the caller's cell and point cannot disagree; p_at may lead the database's clock by 5
-- minutes, for device clocks.
create or replace function fleet.learned_place_observe(p_tenant uuid, p_vehicle uuid, p_trip uuid, p_kind text,
                                                       p_cell_size integer, p_cell_lat integer, p_cell_lon integer,
                                                       p_lat double precision, p_lon double precision,
                                                       p_at timestamptz, p_name text default null)
returns table(place_id uuid, is_new boolean, visits integer)
language plpgsql volatile
security definer set search_path = pg_catalog, fleet
as $$
declare
    v_name text;
    v_place uuid;
    v_new boolean;
    v_visits integer;
    v_counted integer;
begin
    perform set_config('app.bypass_rls', 'on', true);
    if p_kind is null or p_kind not in ('turn', 'stop') then
        raise exception 'a learned place is a turn or a stop' using errcode = 'RD400', hint = 'kind_invalid';
    end if;
    if p_cell_size is null or p_cell_size not between 1 and 1000000
       or p_cell_lat is null
       or p_cell_lat not between floor(-90000000.0 / p_cell_size) and floor(90000000.0 / p_cell_size)
       or p_cell_lon is null
       or p_cell_lon not between floor(-180000000.0 / p_cell_size) and floor(180000000.0 / p_cell_size) then
        raise exception 'a cell is a size of 1..1000000 micro-degrees and the indices of a point on earth'
            using errcode = 'RD400', hint = 'cell_invalid';
    end if;
    if p_lat is null or p_lon is null or p_at is null
       or not (p_lat between -90 and 90) or not (p_lon between -180 and 180)
       or p_lat * 1000000 < p_cell_lat::double precision * p_cell_size - 1
       or p_lat * 1000000 > (p_cell_lat + 1)::double precision * p_cell_size + 1
       or p_lon * 1000000 < p_cell_lon::double precision * p_cell_size - 1
       or p_lon * 1000000 > (p_cell_lon + 1)::double precision * p_cell_size + 1
       or p_at > now() + interval '5 minutes' then
        raise exception 'the point is off the earth, outside its cell, or in the future'
            using errcode = 'RD400', hint = 'point_invalid';
    end if;
    v_name := fleet.learned_place_name(p_name);
    if not exists (select 1 from trips.trips t
                   where t.id = p_trip and t.tenant_id = p_tenant and t.vehicle_id = p_vehicle
                     and t.status <> 'live'
                     and t.close_reason = case p_kind when 'turn' then 'turned_back' else 'long_stop' end) then
        raise exception 'no such trip of that vehicle closed as a %', p_kind
            using errcode = 'RD404', hint = 'trip_not_found';
    end if;

    select lv.place_id into v_place from fleet.learned_place_visits lv where lv.trip_id = p_trip;
    if v_place is not null then
        return query select lp.id, false, lp.visits from fleet.learned_places lp where lp.id = v_place;
        return;
    end if;

    insert into fleet.learned_places as lp (tenant_id, cell_size, cell_lat, cell_lon, kind, name, name_source, lat,
                                            lon, visits, first_seen, last_seen)
    values (p_tenant, p_cell_size, p_cell_lat, p_cell_lon, p_kind, v_name,
            case when v_name is not null then 'geocoder' end, p_lat, p_lon, 1, p_at, p_at)
    on conflict (tenant_id, cell_size, cell_lat, cell_lon, kind) do update set first_seen = lp.first_seen
    returning lp.id, lp.xmax = 0, lp.visits into v_place, v_new, v_visits;

    insert into fleet.learned_place_visits as lv (trip_id, tenant_id, place_id, vehicle_id, at, lat, lon)
    values (p_trip, p_tenant, v_place, p_vehicle, p_at, p_lat, p_lon)
    on conflict (trip_id) do nothing;
    get diagnostics v_counted = row_count;
    if v_counted = 0 then
        if v_new then
            delete from fleet.learned_places lp where lp.id = v_place;
        end if;
        return query select lp.id, false, lp.visits from fleet.learned_places lp
                     where lp.id = (select lv.place_id from fleet.learned_place_visits lv where lv.trip_id = p_trip);
        return;
    end if;

    if not v_new then
        update fleet.learned_places lp
        set visits = lp.visits + 1,
            lat = (lp.lat * lp.visits + p_lat) / (lp.visits + 1),
            lon = (lp.lon * lp.visits + p_lon) / (lp.visits + 1),
            first_seen = least(lp.first_seen, p_at),
            last_seen = greatest(lp.last_seen, p_at),
            name = coalesce(lp.name, v_name),
            name_source = case when lp.name is null and v_name is not null then 'geocoder' else lp.name_source end
        where lp.id = v_place
        returning lp.visits into v_visits;
    end if;
    return query select v_place, v_new, v_visits;
end $$;
