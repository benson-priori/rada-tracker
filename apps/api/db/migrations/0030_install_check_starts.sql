-- install: the server's start of each safety check's window (A9), so a window is measured on the database's clock
-- rather than one the caller chooses, and a unit swap starts fresh windows. The evidence for a recorded pass (A2)
-- is read from telemetry after this time. One row per (job, kind); the IMEI names the unit the window belongs to.
create table install.job_check_starts(
    tenant_id uuid not null references tenancy.tenants(id),
    job_id uuid not null references install.jobs(id),
    kind text not null check (kind in ('power', 'ignition', 'gps', 'sim')),
    imei text not null check (imei ~ '^[0-9]{15}$'),
    started_at timestamptz not null default now(),
    by_user uuid not null references identity.users(id),
    primary key (job_id, kind)
);
alter table install.job_check_starts enable row level security;
alter table install.job_check_starts force row level security;
