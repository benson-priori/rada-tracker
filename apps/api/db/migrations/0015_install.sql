-- install: the field workflow that moves a device from Rada's inventory onto a customer's vehicle.
-- A job is a small state machine and every step is its own row, because the technician works on a phone with one
-- bar of signal: a lost response must be retryable without creating a second check, a second photo or a second
-- job. There is no foreign key to devices.devices (inventory is Rada's, a job is a tenant fact, and ADR-0027
-- decision 4 explains why the tenant table must not constrain against rows its policy cannot see).
create table install.requests(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid references fleet.vehicles(id),
    plate text not null check (plate ~ '^[A-Z0-9][A-Z0-9 -]{1,15}$'),
    contact_phone text not null check (contact_phone ~ '^[+]254[0-9]{9}$'),
    notes text check (length(notes) <= 500),
    status text not null default 'new' check (status in ('new', 'scheduled', 'done', 'cancelled')),
    created_by uuid not null references identity.users(id),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create unique index requests_one_open_per_plate on install.requests(plate) where status in ('new', 'scheduled');
create index requests_by_tenant on install.requests(tenant_id, created_at desc);
alter table install.requests enable row level security;
alter table install.requests force row level security;

-- A technician is an identity.users row of kind technician; this table adds who employs them and which fleets
-- they may be scheduled on. fleets_allowed null means every tenant.
create table install.technicians(
    user_id uuid primary key references identity.users(id),
    employer text not null check (length(employer) between 1 and 60),
    fleets_allowed uuid[],
    active boolean not null default true,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table install.jobs(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    request_id uuid not null references install.requests(id),
    vehicle_id uuid references fleet.vehicles(id),
    technician_id uuid not null references install.technicians(user_id),
    status text not null default 'scheduled'
        check (status in ('scheduled', 'checks_running', 'live', 'returned', 'cancelled')),
    imei text check (imei ~ '^[0-9]{15}$'),
    scheduled_for timestamptz not null,
    started_at timestamptz,
    activated_at timestamptz,
    returned_at timestamptz,
    return_reason text check (length(return_reason) between 1 and 200),
    created_by uuid not null references identity.users(id),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check (status <> 'live' or (imei is not null and vehicle_id is not null and activated_at is not null)),
    check (status <> 'returned' or (returned_at is not null and return_reason is not null))
);
create unique index jobs_one_open_per_request on install.jobs(request_id)
    where status in ('scheduled', 'checks_running');
create unique index jobs_one_open_per_imei on install.jobs(imei)
    where imei is not null and status in ('checks_running');
create index jobs_by_technician on install.jobs(technician_id, scheduled_for desc);
create index jobs_by_tenant on install.jobs(tenant_id, scheduled_for desc);
alter table install.jobs enable row level security;
alter table install.jobs force row level security;

create table install.job_checks(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    job_id uuid not null references install.jobs(id),
    kind text not null check (kind in ('power', 'ignition', 'gps', 'sim', 'tamper', 'mounting')),
    result text not null check (result in ('pass', 'fail')),
    value jsonb not null default '{}'::jsonb check (jsonb_typeof(value) = 'object'),
    at timestamptz not null default now(),
    by_user uuid not null references identity.users(id)
);
create unique index job_checks_one_per_kind on install.job_checks(job_id, kind);
alter table install.job_checks enable row level security;
alter table install.job_checks force row level security;

-- Photo metadata only: the database never holds an image. storage_key is the object the app uploaded.
create table install.job_photos(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    job_id uuid not null references install.jobs(id),
    kind text not null check (kind in ('before', 'after', 'plate', 'mounting')),
    storage_key text not null check (length(storage_key) between 1 and 200),
    sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
    bytes integer not null check (bytes between 1 and 20000000),
    content_type text not null check (content_type in ('image/jpeg', 'image/png')),
    at timestamptz not null default now(),
    by_user uuid not null references identity.users(id)
);
create unique index job_photos_one_per_kind on install.job_photos(job_id, kind);
create unique index job_photos_one_per_digest on install.job_photos(job_id, sha256);
alter table install.job_photos enable row level security;
alter table install.job_photos force row level security;
