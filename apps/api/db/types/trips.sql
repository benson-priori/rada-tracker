-- trips composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- expected_cents and taken_cents are here from the start and stay null until the payments module fills them, so
-- the app's trip screen needs no second shape later.
do $$ begin
    create type trips.trip_t as (
        id uuid,
        tenant_id uuid,
        vehicle_id uuid,
        plate text,
        imei text,
        status text,
        started_at timestamptz,
        ended_at timestamptz,
        start_zone text,
        end_zone text,
        via jsonb,
        far_point jsonb,
        distance_m integer,
        duration_s integer,
        max_speed integer,
        stops integer,
        route_key text,
        zone_set_version integer,
        engine_version integer,
        stale_close boolean,
        expected_cents integer,
        taken_cents integer
    );
exception when duplicate_object then null; end $$;
do $$ begin
    alter type trips.trip_t add attribute close_reason text;
exception when duplicate_column then null; end $$;
do $$ begin
    alter type trips.trip_t add attribute reasons text[];
    alter type trips.trip_t add attribute threshold_version integer;
    alter type trips.trip_t add attribute departure_odometer_m bigint;
    alter type trips.trip_t add attribute arrival_odometer_m bigint;
    alter type trips.trip_t add attribute km_source text;
    alter type trips.trip_t add attribute checkpoints_passed smallint;
    alter type trips.trip_t add attribute checkpoints_total smallint;
exception when duplicate_column then null; end $$;
