-- trips.trip_row: project a trip onto trips.trip_t, with the plate the owner recognises.
-- Callers: procedures only, after the caller established its RLS context.
-- Parameters: the trip id.
-- Raises: nothing (a null composite when the trip is not visible).
-- Invariants: read-only.
create or replace function trips.trip_row(p_trip uuid)
returns trips.trip_t
language sql stable
security definer set search_path = pg_catalog, trips
as $$
    select (t.id, t.tenant_id, t.vehicle_id, v.plate, t.imei, t.status, t.started_at, t.ended_at, t.start_zone,
            t.end_zone, t.via, t.far_point, t.distance_m, t.duration_s, t.max_speed, t.stops, t.route_key,
            t.zone_set_version, t.engine_version, t.stale_close, t.expected_cents,
            t.taken_cents, t.close_reason, t.reasons, t.threshold_version, t.departure_odometer_m,
            t.arrival_odometer_m, t.km_source, t.checkpoints_passed, t.checkpoints_total)::trips.trip_t
    from trips.trips t
    join fleet.vehicles v on v.id = t.vehicle_id
    where t.id = p_trip
$$;
