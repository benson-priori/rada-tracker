-- alerts: incidents worth a human's attention, the outbox of messages about them, and the platform's durable SMS
-- cost meter. Three rules shape these tables.
-- One, an incident is one row: (tenant_id, dedupe_key) is unique, so raising it again counts an occurrence.
-- Two, a notification never holds a phone number; the claim resolves the destination at send time, and
-- (tenant_id, user_id, channel, dedupe_key) is unique, so the same notice is never queued twice for one person.
-- Three, money and caps are counted in SQL with one conditional update, never read-modify-write in a process, and
-- there is no "no limit" state: the settings row is seeded here and every limit is not null.
create table alerts.settings(
    id boolean primary key default true check (id),
    sms_budget_cents bigint not null check (sms_budget_cents between 1 and 100000000),
    sms_message_cap integer not null check (sms_message_cap between 1 and 1000000),
    tenant_daily_cap integer not null check (tenant_daily_cap between 1 and 1000000),
    notice_share_pct integer not null check (notice_share_pct between 10 and 100),
    quiet_start time not null,
    quiet_end time not null,
    updated_at timestamptz not null default now(),
    updated_by uuid references identity.users(id)
);
insert into alerts.settings(sms_budget_cents, sms_message_cap, tenant_daily_cap, notice_share_pct, quiet_start, quiet_end)
values (50000, 500, 50, 70, '21:00', '06:30');

create table alerts.alerts(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    vehicle_id uuid references fleet.vehicles(id),
    trip_id uuid references trips.trips(id),
    kind text not null check (kind ~ '^[a-z_.]{1,40}$'),
    severity text not null check (severity in ('info', 'warning', 'critical')),
    dedupe_key text not null check (length(dedupe_key) between 1 and 200),
    title text not null check (length(title) between 1 and 120),
    body text not null default '' check (length(body) <= 500),
    payload jsonb not null default '{}'::jsonb check (jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 8192),
    status text not null default 'open' check (status in ('open', 'acknowledged', 'resolved')),
    occurrences integer not null default 1 check (occurrences >= 1),
    raised_at timestamptz not null default now(),
    operating_day date not null,
    last_seen_at timestamptz not null default now(),
    acknowledged_at timestamptz,
    acknowledged_by uuid references identity.users(id),
    resolved_at timestamptz,
    resolved_by uuid references identity.users(id),
    resolution_note text check (length(resolution_note) <= 200),
    check (trip_id is null or vehicle_id is not null),
    check (status = 'open' or acknowledged_at is not null or resolved_at is not null),
    check (status <> 'resolved' or resolved_at is not null)
);
create unique index alerts_one_per_incident on alerts.alerts(tenant_id, dedupe_key);
create index alerts_by_tenant on alerts.alerts(tenant_id, raised_at desc, id desc);
create index alerts_by_kind_vehicle_day on alerts.alerts(tenant_id, kind, vehicle_id, operating_day);
alter table alerts.alerts enable row level security;
alter table alerts.alerts force row level security;

create table alerts.notifications(
    id bigint generated always as identity primary key,
    tenant_id uuid not null references tenancy.tenants(id),
    user_id uuid not null references identity.users(id),
    alert_id uuid references alerts.alerts(id),
    channel text not null check (channel in ('sms')),
    template text not null check (template ~ '^[a-z_.]{1,40}$'),
    params jsonb not null default '{}'::jsonb check (jsonb_typeof(params) = 'object' and octet_length(params::text) <= 4096),
    dedupe_key text not null check (length(dedupe_key) between 1 and 200),
    severity text not null check (severity in ('info', 'warning', 'critical')),
    status text not null default 'queued'
        check (status in ('queued', 'claimed', 'parked', 'sent', 'failed', 'unknown', 'expired')),
    attempts integer not null default 0 check (attempts between 0 and 100),
    last_error text check (last_error ~ '^[a-z][a-z0-9_]{0,63}$'),
    last_outcome text check (last_outcome in ('sent', 'retry', 'failed', 'parked', 'unknown')),
    not_before timestamptz,
    expires_at timestamptz not null,
    claimed_by text check (claimed_by ~ '^[A-Za-z0-9:_.-]{1,64}$'),
    claimed_at timestamptz,
    lease_until timestamptz,
    send_started_at timestamptz,
    cap_day date,
    created_at timestamptz not null default now(),
    sent_at timestamptz,
    updated_at timestamptz not null default now(),
    check (status <> 'queued' or not_before is not null),
    check (status <> 'claimed' or (claimed_by is not null and lease_until is not null)),
    check (status <> 'sent' or sent_at is not null)
);
create unique index notifications_once on alerts.notifications(tenant_id, user_id, channel, dedupe_key);
create index notifications_claimable on alerts.notifications(not_before) where status in ('queued', 'parked');
create index notifications_leases on alerts.notifications(lease_until) where status = 'claimed';
create index notifications_expiring on alerts.notifications(expires_at) where status in ('queued', 'parked');
create index notifications_by_tenant on alerts.notifications(tenant_id, id desc);
create index notifications_parked_by_reason on alerts.notifications(last_error, tenant_id) where status = 'parked';
alter table alerts.notifications enable row level security;
alter table alerts.notifications force row level security;

-- How many SMS each tenant has used per operating day; the slot is taken at claim, once per notification.
create table alerts.tenant_days(
    tenant_id uuid not null references tenancy.tenants(id),
    day date not null,
    sms_count integer not null default 0 check (sms_count >= 0),
    primary key (tenant_id, day)
);
alter table alerts.tenant_days enable row level security;
alter table alerts.tenant_days force row level security;

create table alerts.tenant_caps(
    tenant_id uuid primary key references tenancy.tenants(id),
    sms_daily_cap integer not null check (sms_daily_cap between 0 and 100000),
    updated_at timestamptz not null default now(),
    updated_by uuid not null references identity.users(id)
);
alter table alerts.tenant_caps enable row level security;
alter table alerts.tenant_caps force row level security;

-- The SMS meter. Platform-wide, so no tenant column: an OTP is sent before anyone is a member of anything.
-- Reached only through procedures; no process role holds a table privilege.
create table alerts.sms_days(
    day date primary key,
    budget_cents bigint not null check (budget_cents >= 1),
    message_cap integer not null check (message_cap >= 1),
    notice_share_pct integer not null check (notice_share_pct between 10 and 100),
    spent_cents bigint not null default 0 check (spent_cents >= 0),
    messages integer not null default 0 check (messages >= 0),
    reserved_cents bigint not null default 0 check (reserved_cents >= 0),
    reserved_count integer not null default 0 check (reserved_count >= 0),
    refused integer not null default 0 check (refused >= 0),
    updated_at timestamptz not null default now()
);

create table alerts.sms_reservations(
    key text primary key check (key ~ '^[A-Za-z0-9:_.-]{1,128}$'),
    day date not null,
    class text check (class in ('otp', 'notice')),
    estimate_cents integer not null check (estimate_cents between 0 and 100000),
    status text not null check (status in ('open', 'settled')),
    outcome text check (outcome in ('accepted', 'rejected', 'temporary', 'permanent', 'indeterminate')),
    actual_cents integer check (actual_cents between 0 and 100000),
    reserved_at timestamptz,
    settled_at timestamptz,
    check (status <> 'open' or (reserved_at is not null and outcome is null)),
    check (status <> 'settled' or (outcome is not null and settled_at is not null))
);
create index sms_reservations_open on alerts.sms_reservations(reserved_at) where status = 'open';
create index sms_reservations_settled on alerts.sms_reservations(settled_at) where status = 'settled';
