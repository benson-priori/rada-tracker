-- The bounded replay: the trip engine run once over a vehicle's history span (trips.history_spans, set by
-- fleet.legacy_backdate_link), apart from the live engine.
-- Callers: rada_api (radactl, a super with legacy_import). Each starts with identity.assert_staff, so it raises
-- RD403 actor_unknown, actor_disabled, not_staff or permission_denied before anything else.
-- Invariants shared by all three: the replay never touches trips.engine_states, never writes a live trip, an outbox
-- event or odometer km, so the live engine, its cursor, the notices and the money carry on as they were. Its trips
-- start and end inside the span, where trips.is_history keeps them out of expected takings and payment alerts. The
-- reads write no audit row; history_apply writes one per call.

-- trips.history_plan: what the replay of one vehicle needs: the span, its device and the zones to read it with.
-- Parameters: p_actor, p_vehicle.
-- Raises: RD404 vehicle_not_found, history_none; RD409 zones_unpublished.
-- Invariants: the zones are the tenant's newest published set, the one the live engine reads
-- (fleet.zone_set_for_engine), and routes are that set's learned routes (fleet.zone_routes_json).
do $$ begin
    if pg_get_function_result(to_regprocedure('trips.history_plan(uuid, uuid)')) not like '%routes%' then
        drop function trips.history_plan(uuid, uuid);
    end if;
end $$;
create or replace function trips.history_plan(p_actor uuid, p_vehicle uuid)
returns table(tenant_id uuid, imei text, from_at timestamptz, until timestamptz, zone_set_version integer,
              zones jsonb, routes jsonb)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_tenant uuid;
    v_span trips.history_spans;
    v_version integer;
    v_zones jsonb;
    v_routes jsonb;
begin
    perform identity.assert_staff(p_actor, 'legacy_import');
    perform set_config('app.bypass_rls', 'on', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    select * into v_span from trips.history_spans h where h.vehicle_id = p_vehicle;
    if v_span.vehicle_id is null then
        raise exception 'the vehicle has no history span' using errcode = 'RD404', hint = 'history_none';
    end if;
    select z.version, z.zones, z.routes into v_version, v_zones, v_routes
    from fleet.zone_set_for_engine(v_tenant) z;
    if v_version is null then
        raise exception 'the owner has no published zones' using errcode = 'RD409', hint = 'zones_unpublished';
    end if;
    return query select v_tenant, v_span.imei, v_span.from_at, v_span.until, v_version, v_zones, v_routes;
end $$;

-- trips.history_positions: the positions of a vehicle's history span after a time cursor, for the replay.
-- Parameters: p_actor, p_vehicle, p_after (exclusive; null = from the span's start), p_limit (clamped to 1..5000).
-- Raises: RD404 history_none.
-- Invariants: as telemetry.positions_since, bounded to the span's device and to from_at <= time < until: never a
-- quarantined row, ordered by (time, seq), and a time group is never split by the limit. Legacy and native rows
-- alike, so a native stretch before the link's old start is replayed too.
create or replace function trips.history_positions(p_actor uuid, p_vehicle uuid, p_after timestamptz,
                                                   p_limit integer default 5000)
returns setof telemetry.position_t
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_span trips.history_spans;
    v_after timestamptz;
    v_limit integer := greatest(1, least(coalesce(p_limit, 5000), 5000));
    v_cut timestamptz;
begin
    perform identity.assert_staff(p_actor, 'legacy_import');
    perform set_config('app.bypass_rls', 'on', true);
    select * into v_span from trips.history_spans h where h.vehicle_id = p_vehicle;
    if v_span.vehicle_id is null then
        raise exception 'the vehicle has no history span' using errcode = 'RD404', hint = 'history_none';
    end if;
    v_after := greatest(coalesce(p_after, '-infinity'::timestamptz), v_span.from_at - interval '1 microsecond');
    select p.time into v_cut
    from telemetry.positions p
    where p.imei = v_span.imei and p.time > v_after and p.time < v_span.until and not p.quarantined
    order by p.time
    limit 1 offset v_limit - 1;
    if not found then
        v_cut := 'infinity'::timestamptz;
    end if;
    return query
        select p.seq, p.imei, p.time, p.received_at, p.lat, p.lon, p.alt, p.angle, p.sats, p.speed, p.priority,
               p.event_io, p.io, p.quarantined
        from telemetry.positions p
        where p.imei = v_span.imei and p.time > v_after and p.time < v_span.until and p.time <= v_cut
          and not p.quarantined
        order by p.time, p.seq;
end $$;

-- trips.history_apply: write the closed trips the replay found in a vehicle's history span.
-- Parameters: p_actor, p_vehicle, p_engine_version, p_trips (at most 500, the trip shape of trips.engine_apply,
-- each closed: done or short, with a reason the engine knows), p_excursions (at most 500, as
-- trips.excursions_apply takes them).
-- Raises: RD404 vehicle_not_found, history_none; RD400 trips_invalid, trip_times_invalid, excursions_invalid;
-- RD409 outside_history, live_trip_conflict.
-- Invariants: a trip or an excursion starts at or after from_at and ends no later than until, so a drive that
-- crosses the end of the span is cut there by the replay rather than written into the live engine's time. Upserted on
-- (vehicle_id, started_at) as engine_apply does, keeping what payments set, so a rerun with the same engine version
-- and zones rewrites the same rows; a live row at that start is never overwritten. The trip's device is the link's
-- at its start. Excursions are upserted on (vehicle_id, exited_at) the same way. All of it or none of it.
-- Returns the number of trips written.
drop function if exists trips.history_apply(uuid, uuid, integer, jsonb);
create or replace function trips.history_apply(p_actor uuid, p_vehicle uuid, p_engine_version integer, p_trips jsonb,
                                               p_excursions jsonb default '[]'::jsonb)
returns integer
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_tenant uuid;
    v_span trips.history_spans;
    v_t jsonb;
    v_started timestamptz;
    v_ended timestamptz;
    v_first timestamptz;
    v_last timestamptz;
    v_imei text;
    v_reasons text[];
    v_trip uuid;
    v_n integer := 0;
    v_x record;
begin
    perform identity.assert_staff(p_actor, 'legacy_import');
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    select * into v_span from trips.history_spans h where h.vehicle_id = p_vehicle;
    if v_span.vehicle_id is null then
        raise exception 'the vehicle has no history span' using errcode = 'RD404', hint = 'history_none';
    end if;
    if p_trips is null or jsonb_typeof(p_trips) <> 'array' or jsonb_array_length(p_trips) > 500 then
        raise exception 'trips must be an array of at most 500' using errcode = 'RD400', hint = 'trips_invalid';
    end if;

    for v_t in select e from jsonb_array_elements(p_trips) e loop
        if jsonb_typeof(v_t) <> 'object' or (v_t ->> 'status') is null or (v_t ->> 'status') not in ('done', 'short')
           or (v_t ? 'route_key' and (v_t ->> 'route_key') !~ '^[a-z0-9-]{1,60}$') then
            raise exception 'each trip is closed, with a route key of [a-z0-9-]'
                using errcode = 'RD400', hint = 'trips_invalid';
        end if;
        v_reasons := trips.trip_reasons(coalesce(p_engine_version, 1), v_t);
        begin
            v_started := (v_t ->> 'started_at')::timestamptz;
            v_ended := (v_t ->> 'ended_at')::timestamptz;
        exception when others then
            raise exception 'trip times must be timestamps' using errcode = 'RD400', hint = 'trip_times_invalid';
        end;
        if v_started is null or v_ended is null or v_ended <= v_started then
            raise exception 'a finished trip needs ended_at after started_at'
                using errcode = 'RD400', hint = 'trip_times_invalid';
        end if;
        if v_started < v_span.from_at or v_ended > v_span.until then
            raise exception 'the trip lies outside the vehicle''s history span'
                using errcode = 'RD409', hint = 'outside_history';
        end if;
        if exists (select 1 from trips.trips t
                   where t.vehicle_id = p_vehicle and t.started_at = v_started and t.status = 'live') then
            raise exception 'a live trip starts there' using errcode = 'RD409', hint = 'live_trip_conflict';
        end if;
        select d.imei into v_imei from fleet.vehicle_devices d
        where d.vehicle_id = p_vehicle and d.effective_from <= v_started
          and (d.effective_to is null or d.effective_to > v_started);
        insert into trips.trips(tenant_id, vehicle_id, imei, status, started_at, ended_at, start_zone, end_zone,
                                via, far_point, distance_m, duration_s, max_speed, stops, route_key,
                                zone_set_version, engine_version, operating_day, close_reason, reasons)
        values (v_tenant, p_vehicle, v_imei, v_t ->> 'status', v_started, v_ended,
                left(v_t ->> 'start_zone', 60), left(v_t ->> 'end_zone', 60),
                coalesce(v_t -> 'via', '[]'::jsonb), v_t -> 'far_point',
                (v_t ->> 'distance_m')::integer, (v_t ->> 'duration_s')::integer,
                (v_t ->> 'max_speed')::integer, (v_t ->> 'stops')::integer, v_t ->> 'route_key',
                (v_t ->> 'zone_set_version')::integer, coalesce(p_engine_version, 1),
                core.operating_day(v_started), v_t ->> 'reason', v_reasons)
        on conflict (vehicle_id, started_at) do update
            set imei = excluded.imei, status = excluded.status, ended_at = excluded.ended_at,
                start_zone = excluded.start_zone, end_zone = excluded.end_zone, via = excluded.via,
                far_point = excluded.far_point, distance_m = excluded.distance_m,
                duration_s = excluded.duration_s, max_speed = excluded.max_speed, stops = excluded.stops,
                route_key = excluded.route_key, zone_set_version = excluded.zone_set_version,
                engine_version = excluded.engine_version, operating_day = excluded.operating_day,
                close_reason = excluded.close_reason, reasons = excluded.reasons, stale_close = false,
                updated_at = now()
        returning id into v_trip;
        perform trips.trip_details_apply(v_trip, v_t);
        v_n := v_n + 1;
        v_first := least(v_first, v_started);
        v_last := greatest(v_last, v_ended);
    end loop;
    select * into v_x from trips.excursions_apply(p_vehicle, v_tenant, p_engine_version, p_excursions, 500);
    if v_x.first_exit < v_span.from_at or v_x.last_end > v_span.until then
        raise exception 'an excursion lies outside the vehicle''s history span'
            using errcode = 'RD409', hint = 'outside_history';
    end if;

    perform audit.record(p_actor, v_tenant, 'trips.history_applied',
                         jsonb_build_object('vehicle', p_vehicle, 'trips', v_n, 'first', v_first, 'last', v_last,
                                            'excursions', v_x.written));
    return v_n;
end $$;
