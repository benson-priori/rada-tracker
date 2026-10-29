-- fleet composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- fleet.vehicle_t carries the device and payment target currently in force as flat fields, so the app's list
-- view needs one call; the full history is in fleet.payment_targets_list.
do $$ begin
    create type fleet.vehicle_t as (
        id uuid,
        tenant_id uuid,
        plate text,
        model text,
        seats integer,
        status text,
        current_imei text,
        device_since timestamptz,
        payment_target_kind text,
        payment_target_ref text,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type fleet.payment_target_t as (
        id uuid,
        vehicle_id uuid,
        kind text,
        till text,
        paybill text,
        account_ref text,
        effective_from timestamptz,
        effective_to timestamptz,
        set_by uuid,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type fleet.vehicle_device_t as (
        id uuid,
        vehicle_id uuid,
        imei text,
        effective_from timestamptz,
        effective_to timestamptz,
        linked_by uuid,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type fleet.zone_set_t as (
        id uuid,
        tenant_id uuid,
        version integer,
        status text,
        zones integer,
        published_at timestamptz,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type fleet.zone_t as (
        id uuid,
        zone_set_id uuid,
        name text,
        lat double precision,
        lon double precision,
        radius_m integer,
        main boolean
    );
exception when duplicate_object then null; end $$;

-- stale marks a vehicle whose device has not reported for more than 10 minutes, so the live map can grey it out
-- without every client inventing its own threshold.
do $$ begin
    create type fleet.vehicle_position_t as (
        vehicle_id uuid,
        plate text,
        imei text,
        "time" timestamptz,
        received_at timestamptz,
        lat double precision,
        lon double precision,
        angle integer,
        speed integer,
        ignition integer,
        online boolean,
        stale boolean
    );
exception when duplicate_object then null; end $$;
do $$ begin alter type fleet.vehicle_position_t add attribute quarantined boolean;
exception when duplicate_column then null; end $$;
do $$ begin alter type fleet.vehicle_position_t add attribute moving boolean;
exception when duplicate_column then null; end $$;
do $$ begin alter type fleet.vehicle_position_t add attribute zone_name text;
exception when duplicate_column then null; end $$;

-- fleet.learned_place_t: a learned place for the owner's list. visits_7d counts the visits of the last seven days;
-- inside_zone names the newest published zone covering the mean point, so a screen can hide places already drawn.
-- The cell is a cache key, not something a person reads, so it is not on the type.
do $$ begin
    create type fleet.learned_place_t as (
        id uuid,
        tenant_id uuid,
        kind text,
        name text,
        name_source text,
        lat double precision,
        lon double precision,
        visits integer,
        visits_7d integer,
        first_seen timestamptz,
        last_seen timestamptz,
        status text,
        zone_id uuid,
        inside_zone text
    );
exception when duplicate_object then null; end $$;
