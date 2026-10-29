-- telemetry composites. position_t is one stored position; latest_t joins a device with its latest position. Append-only.
do $$ begin
    create type telemetry.position_t as (
        seq bigint,
        imei text,
        time timestamptz,
        received_at timestamptz,
        lat double precision,
        lon double precision,
        alt integer,
        angle integer,
        sats integer,
        speed integer,
        priority integer,
        event_io integer,
        io jsonb,
        quarantined boolean
    );
exception when duplicate_object then null; end $$;
do $$ begin
    create type telemetry.latest_t as (
        imei text,
        plate text,
        tenant_id uuid,
        time timestamptz,
        received_at timestamptz,
        lat double precision,
        lon double precision,
        alt integer,
        angle integer,
        sats integer,
        speed integer,
        ignition integer,
        io jsonb,
        online boolean,
        quarantined boolean
    );
exception when duplicate_object then null; end $$;
