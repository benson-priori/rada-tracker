-- trips.trip_details_apply: write what one trip object carries beyond its row's core, right after the trip is written.
-- Callers: procedures only (trips.engine_apply, trips.history_apply, trips.rerun_apply), so the three writers keep
-- the same details. Not granted.
-- Parameters: p_trip (the trip just written), p_t (its trip object). Optional keys, each absent or null for none:
-- threshold_version, departure_odometer_m, arrival_odometer_m (0..4294967295), km_source ('can' or 'gps'),
-- checkpoints_passed and checkpoints_total (both or neither, 0 <= passed <= total <= 1000), and events, an array of
-- at most 100 objects {type: departed, checkpoint, arrived or closed; at: inside the trip's span; zone}.
-- Raises: RD400 trips_invalid (a detail of the wrong kind, out of range or naming no threshold version, half a
-- checkpoint count, or a malformed event).
-- Invariants: an absent key clears its column, so a rebuilt trip never keeps a detail its new object dropped; the
-- row is updated only when a detail changed. The events replace the trip's stored ones in array order, so a
-- re-sent or rebuilt trip never doubles them. The table's checks (migration 0055) hold the same rules; they are
-- raised here as trips_invalid so the worker gets a hint, not a constraint name.
create or replace function trips.trip_details_apply(p_trip uuid, p_t jsonb)
returns void
language plpgsql volatile
set search_path = pg_catalog
as $$
declare
    v_trip trips.trips;
    v_events jsonb := nullif(p_t -> 'events', 'null'::jsonb);
begin
    select t.* into v_trip from trips.trips t where t.id = p_trip;
    if exists (select 1 from unnest(array['threshold_version', 'departure_odometer_m', 'arrival_odometer_m',
                                          'checkpoints_passed', 'checkpoints_total']) k
               where jsonb_typeof(p_t -> k) not in ('number', 'null'))
       or jsonb_typeof(p_t -> 'km_source') not in ('string', 'null') then
        raise exception 'trip details are numbers, and km_source a string'
            using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    begin
        update trips.trips t
        set threshold_version = d.threshold_version, departure_odometer_m = d.departure_odometer_m,
            arrival_odometer_m = d.arrival_odometer_m, km_source = d.km_source,
            checkpoints_passed = d.checkpoints_passed, checkpoints_total = d.checkpoints_total
        from (select (p_t ->> 'threshold_version')::integer as threshold_version,
                     (p_t ->> 'departure_odometer_m')::bigint as departure_odometer_m,
                     (p_t ->> 'arrival_odometer_m')::bigint as arrival_odometer_m,
                     p_t ->> 'km_source' as km_source,
                     (p_t ->> 'checkpoints_passed')::smallint as checkpoints_passed,
                     (p_t ->> 'checkpoints_total')::smallint as checkpoints_total) d
        where t.id = p_trip
          and (t.threshold_version, t.departure_odometer_m, t.arrival_odometer_m, t.km_source,
               t.checkpoints_passed, t.checkpoints_total)
              is distinct from (d.threshold_version, d.departure_odometer_m, d.arrival_odometer_m, d.km_source,
                                d.checkpoints_passed, d.checkpoints_total);
    exception when invalid_text_representation or numeric_value_out_of_range or check_violation
                   or foreign_key_violation then
        raise exception 'a trip detail is out of range or names no threshold version'
            using errcode = 'RD400', hint = 'trips_invalid';
    end;

    if v_events is not null and (jsonb_typeof(v_events) <> 'array' or jsonb_array_length(v_events) > 100
                                 or exists (select 1 from jsonb_array_elements(v_events) x
                                            where jsonb_typeof(x) <> 'object'
                                               or jsonb_typeof(x -> 'at') is distinct from 'string'
                                               or jsonb_typeof(x -> 'zone') not in ('string', 'null'))) then
        raise exception 'events is an array of at most 100 objects with a time'
            using errcode = 'RD400', hint = 'trips_invalid';
    end if;
    delete from trips.trip_events e where e.trip_id = p_trip;
    begin
        insert into trips.trip_events(trip_id, tenant_id, seq, type, at, zone)
        select p_trip, v_trip.tenant_id, o, x ->> 'type', (x ->> 'at')::timestamptz, left(x ->> 'zone', 60)
        from jsonb_array_elements(coalesce(v_events, '[]'::jsonb)) with ordinality a(x, o);
    exception when invalid_datetime_format or datetime_field_overflow or check_violation or not_null_violation then
        raise exception 'each event has a known type and a time' using errcode = 'RD400', hint = 'trips_invalid';
    end;
    if exists (select 1 from trips.trip_events e
               where e.trip_id = p_trip
                 and (e.at < v_trip.started_at or e.at > coalesce(v_trip.ended_at, 'infinity'::timestamptz))) then
        raise exception 'an event lies outside its trip' using errcode = 'RD400', hint = 'trips_invalid';
    end if;
end $$;
