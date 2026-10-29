-- trips.engine_state_get: the durable state of one vehicle's trip engine and the cursor it consumed to.
-- Callers: rada_worker.
-- Parameters: p_vehicle.
-- Raises: nothing.
-- Invariants: zero rows for a vehicle the engine has never seen, and an empty state with no cursor for one that
-- trips.engine_attempt_failed set aside before its first batch; the worker reads both as "start from the
-- beginning". live_trip is the open trip as a JSON object so the worker learns what it was in the middle of
-- without a second call; its times are in the payloads' fixed-width UTC form (trips.iso_utc), so a consumer may
-- compare them as text. Lifts RLS because the engine works vehicle by vehicle across tenants.
create or replace function trips.engine_state_get(p_vehicle uuid)
returns table(state jsonb, cursor_time timestamptz, cursor_seq bigint, engine_version integer, live_trip jsonb)
language plpgsql stable
security definer set search_path = pg_catalog, trips
as $$
begin
    perform set_config('app.bypass_rls', 'on', true);
    return query
        select s.state, s.cursor_time, s.cursor_seq, s.engine_version,
               (select to_jsonb(t) - 'tenant_id'
                       || jsonb_build_object('started_at', trips.iso_utc(t.started_at),
                                             'ended_at', trips.iso_utc(t.ended_at),
                                             'created_at', trips.iso_utc(t.created_at),
                                             'updated_at', trips.iso_utc(t.updated_at))
                from trips.trips t
                where t.vehicle_id = p_vehicle and t.status = 'live')
        from trips.engine_states s
        where s.vehicle_id = p_vehicle;
end $$;
