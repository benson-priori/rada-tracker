-- install composite types. Append-only: attributes may be added at the end, never renamed or retyped.
-- install.job_t carries the plate as well as the vehicle id, because a technician's screen shows the plate and
-- the job may exist before the vehicle does.
do $$ begin
    create type install.request_t as (
        id uuid,
        tenant_id uuid,
        vehicle_id uuid,
        plate text,
        contact_phone text,
        notes text,
        status text,
        job_id uuid,
        created_by uuid,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type install.technician_t as (
        user_id uuid,
        name text,
        phone text,
        role text,
        employer text,
        fleets_allowed uuid[],
        has_device boolean,
        active boolean,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type install.job_t as (
        id uuid,
        tenant_id uuid,
        request_id uuid,
        vehicle_id uuid,
        plate text,
        technician_id uuid,
        status text,
        imei text,
        scheduled_for timestamptz,
        started_at timestamptz,
        activated_at timestamptz,
        returned_at timestamptz,
        return_reason text,
        created_at timestamptz
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type install.job_check_t as (
        id uuid,
        job_id uuid,
        kind text,
        result text,
        value jsonb,
        at timestamptz,
        by_user uuid
    );
exception when duplicate_object then null; end $$;

do $$ begin
    create type install.job_photo_t as (
        id uuid,
        job_id uuid,
        kind text,
        storage_key text,
        sha256 text,
        bytes integer,
        content_type text,
        at timestamptz
    );
exception when duplicate_object then null; end $$;
