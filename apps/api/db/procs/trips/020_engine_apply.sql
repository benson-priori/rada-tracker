-- trips.engine_apply: persist one batch of the trip engine. All of it or none of it.
-- Callers: rada_worker.
-- Parameters: p_vehicle, p_state (the engine's own state, an object under 64 KiB), p_cursor_time and
-- p_cursor_seq (the last position consumed), p_engine_version, p_trips (the trips this batch created or
-- changed, each closed one with its reason and, under version 2, its reasons, as trips.trip_reasons checks them, and
-- always the trip the engine holds open; each trip's optional details and events are written by
-- trips.trip_details_apply), p_events (what the engine wants on the outbox), p_excursions (at most 100, as
-- trips.excursions_apply takes them; version 1 sends none).
-- Raises: RD404 vehicle_not_found; RD400 state_invalid, trips_invalid, trip_times_invalid, events_invalid,
-- excursions_invalid; RD409 cursor_backwards, live_trip_conflict (the batch itself carries two live trips).
-- Invariants: one transaction, so a worker that dies mid-batch re-reads the same cursor and recomputes the same
-- trips rather than leaving a half-written one. A trip is upserted on (vehicle_id, started_at), so recomputing
-- a batch updates the trip it wrote before instead of adding a second. Trips are applied in started_at order,
-- which is what lets a batch close the live trip and open the next one in the same call. The cursor never
-- retreats, and a batch at exactly the stored cursor is a repeat (a retry, or a second worker with the same
-- batch): it changes nothing and returns zeros. The batch is the engine's whole view of the open trip, so a stored
-- live trip the batch does not name is closed as stale (trips.close_stale, ended at its last known time) before the
-- batch's trips are written; an engine that restarted from scratch therefore recovers instead of being refused for
-- ever. A trip the engine closed is never reopened by a live one; a trip only the stale job closed may be resumed
-- and closed by the engine, because late records are measurements and the stale close was a guess, and the
-- engine's close then clears stale_close. trips.trip_closed is appended once per close: only for a trip this batch
-- moved from absent, live or stale to closed, so a repeated close is dropped and a resumed trip's close follows the
-- stale one as a correction for the same trip_id. Each carries the trip's id; one naming no closed trip of this
-- vehicle, or the trip this batch superseded, is an engine bug and refuses the batch. The trip's device is resolved from the vehicle's device link as
-- it stood at the trip's start, so a trip keeps the tracker that produced it even after the device is swapped.
-- The km of the positions between the stored cursor and the new one are added to trips.odometer_days by
-- trips.odometer_advance, under the same lock and in the same transaction, so they are never counted twice and never
-- come from the worker. The batch's excursions are upserted on (vehicle_id, exited_at), so a recomputed batch
-- rewrites the same ones.
-- Lifts RLS: the tenant comes from the vehicle.
-- Returns the trips written, the events appended (a stale close of a superseded trip included) and the cursor.
drop function if exists trips.engine_apply(uuid, jsonb, timestamptz, bigint, integer, jsonb, jsonb);
create or replace function trips.engine_apply(p_vehicle uuid, p_state jsonb, p_cursor_time timestamptz,
                                              p_cursor_seq bigint, p_engine_version integer, p_trips jsonb,
                                              p_events jsonb default '[]'::jsonb,
                                              p_excursions jsonb default '[]'::jsonb)
returns table(trips_written integer, events_written integer, cursor_time timestamptz)
language plpgsql volatile
security definer set search_path = pg_catalog, trips
as $$
declare
    v_tenant uuid;
    v_prev timestamptz;
    v_prev_seq bigint;
    v_named timestamptz[];
    v_closed timestamptz[] := '{}';
    v_live trips.trips;
    v_superseded uuid;
    v_old trips.trips;
    v_t jsonb;
    v_e jsonb;
    v_started timestamptz;
    v_ended timestamptz;
    v_status text;
    v_reason text;
    v_reasons text[];
    v_payload jsonb;
    v_trip uuid;
    v_imei text;
    v_trips integer := 0;
    v_events integer := 0;
begin
    perform set_config('app.bypass_rls', 'on', true);
    perform set_config('app.tenant_id', '', true);
    select v.tenant_id into v_tenant from fleet.vehicles v where v.id = p_vehicle;
    if v_tenant is null then
        raise exception 'no such vehicle' using errcode = 'RD404', hint = 'vehicle_not_found';
    end if;
    if p_state is null or jsonb_typeof(p_state) <> 'object' or length(p_state::text) > 65536 then
        raise exception 'state must be a json object under 64 KiB' using errcode = 'RD400', hint = 'state_invalid';
    end if;
    if jsonb_typeof(coalesce(p_trips, '[]'::jsonb)) <> 'array' or jsonb_array_length(coalesce(p_trips, '[]'::jsonb)) > 500 then
        raise exception 'trips must be an array of at most 500' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    if jsonb_typeof(coalesce(p_events, '[]'::jsonb)) <> 'array' or jsonb_array_length(coalesce(p_events, '[]'::jsonb)) > 100 then
        raise exception 'events must be an array of at most 100' using errcode = 'RD400', hint = 'events_invalid';
    end if;
    begin
        v_named := array(select (e ->> 'started_at')::timestamptz
                         from jsonb_array_elements(coalesce(p_trips, '[]'::jsonb)) e
                         where jsonb_typeof(e) = 'object');
    exception when others then
        raise exception 'trip times must be timestamps' using errcode = 'RD400', hint = 'trip_times_invalid';
    end;

    insert into trips.engine_states(vehicle_id, tenant_id) values (p_vehicle, v_tenant) on conflict do nothing;
    select s.cursor_time, s.cursor_seq into v_prev, v_prev_seq
    from trips.engine_states s where s.vehicle_id = p_vehicle for update;
    if v_prev is not null and p_cursor_time is not null
       and (p_cursor_time < v_prev or (p_cursor_time = v_prev and p_cursor_seq < v_prev_seq)) then
        raise exception 'the cursor may not retreat from % to %', v_prev, p_cursor_time
            using errcode = 'RD409', hint = 'cursor_backwards';
    end if;
    if v_prev is not null and p_cursor_time = v_prev and p_cursor_seq is not distinct from v_prev_seq then
        return query select 0, 0, v_prev;
        return;
    end if;

    select t.* into v_live from trips.trips t where t.vehicle_id = p_vehicle and t.status = 'live' for update;
    if v_live.id is not null and not (v_live.started_at = any (v_named)) then
        if trips.close_stale(v_live.id, v_live.started_at + make_interval(secs => coalesce(v_live.duration_s, 0)), null) then
            v_superseded := v_live.id;
            v_events := v_events + 1;
        end if;
    end if;

    for v_t in
        select e from jsonb_array_elements(coalesce(p_trips, '[]'::jsonb)) e
        order by (e ->> 'started_at')
    loop
        if jsonb_typeof(v_t) <> 'object' or v_t ->> 'started_at' is null
           or (v_t ->> 'status') not in ('live', 'done', 'short')
           or (v_t ? 'route_key' and (v_t ->> 'route_key') !~ '^[a-z0-9-]{1,60}$') then
            raise exception 'each trip needs started_at, a known status and a route key of [a-z0-9-]'
                using errcode = 'RD400', hint = 'trips_invalid';
        end if;
        v_reason := case when v_t ->> 'status' = 'live' then null else v_t ->> 'reason' end;
        v_reasons := trips.trip_reasons(coalesce(p_engine_version, 1), v_t);
        begin
            v_started := (v_t ->> 'started_at')::timestamptz;
            v_ended := (v_t ->> 'ended_at')::timestamptz;
        exception when others then
            raise exception 'trip times must be timestamps' using errcode = 'RD400', hint = 'trip_times_invalid';
        end;
        v_status := v_t ->> 'status';
        if (v_status <> 'live' and v_ended is null) or (v_ended is not null and v_ended <= v_started) then
            raise exception 'a finished trip needs ended_at after started_at'
                using errcode = 'RD400', hint = 'trip_times_invalid';
        end if;
        select t.* into v_old from trips.trips t
        where t.vehicle_id = p_vehicle and t.started_at = v_started for update;
        if v_status = 'live' and v_old.id is not null and v_old.status <> 'live' and not v_old.stale_close then
            continue;
        end if;
        if v_status = 'live' and exists (select 1 from trips.trips t
                                         where t.vehicle_id = p_vehicle and t.status = 'live'
                                           and t.started_at <> v_started) then
            raise exception 'another trip of this vehicle is still live'
                using errcode = 'RD409', hint = 'live_trip_conflict';
        end if;
        if v_status <> 'live' and (v_old.id is null or v_old.status = 'live' or v_old.stale_close) then
            v_closed := v_closed || v_started;
        end if;
        select d.imei into v_imei from fleet.vehicle_devices d
        where d.vehicle_id = p_vehicle and d.effective_from <= v_started
          and (d.effective_to is null or d.effective_to > v_started);
        insert into trips.trips(tenant_id, vehicle_id, imei, status, started_at, ended_at, start_zone, end_zone,
                                via, far_point, distance_m, duration_s, max_speed, stops, route_key,
                                zone_set_version, engine_version, operating_day, close_reason, reasons)
        values (v_tenant, p_vehicle, v_imei, v_status, v_started, v_ended,
                left(v_t ->> 'start_zone', 60), left(v_t ->> 'end_zone', 60),
                coalesce(v_t -> 'via', '[]'::jsonb), v_t -> 'far_point',
                (v_t ->> 'distance_m')::integer, (v_t ->> 'duration_s')::integer,
                (v_t ->> 'max_speed')::integer, (v_t ->> 'stops')::integer, v_t ->> 'route_key',
                (v_t ->> 'zone_set_version')::integer, coalesce(p_engine_version, 1),
                core.operating_day(v_started), v_reason, v_reasons)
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
        v_trips := v_trips + 1;
    end loop;

    for v_e in select e from jsonb_array_elements(coalesce(p_events, '[]'::jsonb)) e loop
        if jsonb_typeof(v_e) <> 'object' or (v_e ->> 'type') !~ '^[a-z_]+[.][a-z_]+$' then
            raise exception 'each event needs a dotted type' using errcode = 'RD400', hint = 'events_invalid';
        end if;
        v_payload := coalesce(v_e -> 'payload', '{}'::jsonb);
        if jsonb_typeof(v_payload) <> 'object' then
            raise exception 'an event payload is an object' using errcode = 'RD400', hint = 'events_invalid';
        end if;
        if v_e ->> 'type' = 'trips.trip_closed' then
            v_trip := null;
            v_started := null;
            begin
                select t.id, t.started_at into v_trip, v_started from trips.trips t
                where t.vehicle_id = p_vehicle and t.started_at = (v_payload ->> 'started_at')::timestamptz
                  and t.status <> 'live';
            exception when others then
                v_trip := null;
            end;
            if v_trip is null or v_trip = v_superseded then
                raise exception 'trip_closed names no trip the engine closed'
                    using errcode = 'RD400', hint = 'events_invalid';
            end if;
            if not (v_started = any (v_closed)) then
                continue;
            end if;
            v_closed := array_remove(v_closed, v_started);
            v_payload := v_payload || jsonb_build_object('trip_id', v_trip);
        end if;
        perform core.events_append('vehicle:' || p_vehicle::text, v_e ->> 'type',
                                   v_payload || jsonb_build_object('tenant_id', v_tenant, 'vehicle_id', p_vehicle,
                                                                   'at', v_e ->> 'at'));
        v_events := v_events + 1;
    end loop;
    perform trips.excursions_apply(p_vehicle, v_tenant, p_engine_version, p_excursions, 100);

    if p_cursor_time is not null then
        perform trips.odometer_advance(p_vehicle, v_tenant, v_prev, p_cursor_time);
    end if;
    update trips.engine_states s
    set state = p_state, cursor_time = coalesce(p_cursor_time, s.cursor_time),
        cursor_seq = coalesce(p_cursor_seq, s.cursor_seq), engine_version = coalesce(p_engine_version, s.engine_version),
        updated_at = now()
    where s.vehicle_id = p_vehicle;
    return query select v_trips, v_events, coalesce(p_cursor_time, v_prev);
end $$;
