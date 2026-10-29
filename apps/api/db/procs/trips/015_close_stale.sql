-- trips.close_stale: close one live trip as abandoned (internal).
-- Callers: trips.job_close_stale_trips (the tracker fell silent) and trips.engine_apply (the engine's batch no
-- longer names the stored live trip, as after a state reset). Never granted; it lifts RLS itself, as its callers do.
-- Parameters: p_trip, p_ended (the last thing known about the trip), p_end (its last point as {lat, lon}, or null).
-- Returns false when the trip is no longer live, so a caller that raced the engine or another close does nothing.
-- Invariants: the trip ends short with reason stale and stale_close set, so no report counts it as measured, and
-- never before it started. A route key ending in -live ends in -stale instead. trips.trip_closed is appended in the
-- engine's payload shape with the trip id, so a consumer reads one shape whoever closed the trip.
create or replace function trips.close_stale(p_trip uuid, p_ended timestamptz, p_end jsonb)
returns boolean
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v trips.trips;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    update trips.trips t
    set status = 'short', close_reason = 'stale', stale_close = true,
        ended_at = greatest(p_ended, t.started_at + interval '1 second'),
        duration_s = greatest(1, extract(epoch from (greatest(p_ended, t.started_at + interval '1 second')
                                                     - t.started_at))::integer),
        route_key = case when t.route_key like '%-live' then left(t.route_key, -5) || '-stale' else t.route_key end,
        updated_at = now()
    where t.id = p_trip and t.status = 'live'
    returning t.* into v;
    if not found then
        return false;
    end if;
    perform core.events_append('vehicle:' || v.vehicle_id::text, 'trips.trip_closed',
                               jsonb_build_object('trip_id', v.id, 'started_at', trips.iso_utc(v.started_at),
                                                  'ended_at', trips.iso_utc(v.ended_at), 'status', 'short',
                                                  'reason', 'stale', 'start_zone', v.start_zone, 'end_zone', null,
                                                  'route_key', v.route_key, 'distance_m', v.distance_m, 'end', p_end,
                                                  'tenant_id', v.tenant_id, 'vehicle_id', v.vehicle_id,
                                                  'at', trips.iso_utc(v.ended_at)));
    return true;
end $$;
