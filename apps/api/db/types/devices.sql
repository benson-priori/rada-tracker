-- devices composites returned to rada_api. Append-only: add attributes at the end only.
do $$ begin
    create type devices.device_t as (
        imei text,
        model text,
        sim_iccid text,
        firmware text,
        profile text,
        status text,
        tenant_id uuid,
        plate text,
        first_seen timestamptz,
        last_seen timestamptz,
        peer text,
        online boolean,
        quarantined boolean,
        attested_iccid text,
        attested_at timestamptz,
        commissioned_at timestamptz,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;
do $$ begin
    create type devices.command_t as (
        id bigint,
        imei text,
        tenant_id uuid,
        command text,
        status text,
        source text,
        actor uuid,
        created_at timestamptz,
        sent_at timestamptz,
        answered_at timestamptz,
        response text
    );
exception when duplicate_object then null; end $$;
do $$ begin
    create type devices.rejected_t as (
        imei text,
        attempts integer,
        first_seen timestamptz,
        last_seen timestamptz,
        peer text
    );
exception when duplicate_object then null; end $$;
do $$ begin
    create type devices.profile_t as (
        model text,
        name text,
        params jsonb,
        updated_at timestamptz
    );
exception when duplicate_object then null; end $$;
