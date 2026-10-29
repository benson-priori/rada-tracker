-- identity week 2: one seeded permission matrix (names from docs/security/interfaces.md section 2) replacing the
-- week-1 seed tables; credentials, sessions, step-up, mobile devices, login events, rate limits, budgets, phone
-- changes. tenancy: support grants, invites, ownership transfers. The database stores hashes only.
create table identity.permission_matrix(
    kind text not null check (kind in ('owner_user', 'staff', 'technician', 'support_grant')),
    role text not null check (role ~ '^[a-z_]{3,20}$'),
    perm text not null check (perm ~ '^[a-z_]{3,40}$'),
    primary key (kind, role, perm)
);
insert into identity.permission_matrix(kind, role, perm)
select k, r, unnest(p) from (values
    ('owner_user', 'owner',   array['fleet_view', 'payments_view', 'devices_view', 'export', 'audit_view_own', 'phone_change',
                                    'alerts_manage', 'vehicles_edit', 'zones_edit', 'cash_record', 'payments_assign',
                                    'commands_send', 'payment_target_edit', 'team_manage', 'billing_manage',
                                    'support_grant', 'ownership_transfer', 'audit_view']),
    ('owner_user', 'manager', array['fleet_view', 'payments_view', 'devices_view', 'export', 'audit_view_own', 'phone_change',
                                    'alerts_manage', 'vehicles_edit', 'zones_edit', 'cash_record', 'payments_assign',
                                    'commands_send']),
    ('owner_user', 'viewer',  array['fleet_view', 'payments_view', 'devices_view', 'export', 'audit_view_own', 'phone_change']),
    ('owner_user', 'member',  array['fleet_view', 'payments_view', 'devices_view', 'export', 'audit_view_own', 'phone_change',
                                    'alerts_manage']),
    ('staff', 'super',   array['overview', 'customers_view', 'customers_edit', 'password_change', 'customer_package_edit',
                               'customer_billing_edit', 'packages_view', 'packages_edit', 'inventory_view', 'inventory_edit',
                               'technicians_view', 'technicians_edit', 'staff_manage', 'audit_view_all', 'fleet_view_granted']),
    ('staff', 'ops',     array['overview', 'customers_view', 'customers_edit', 'password_change', 'packages_view',
                               'inventory_view', 'inventory_edit', 'technicians_view', 'technicians_edit', 'fleet_view_granted']),
    ('staff', 'finance', array['overview', 'customers_view', 'password_change', 'customer_package_edit',
                               'customer_billing_edit', 'packages_view']),
    ('staff', 'support', array['overview', 'customers_view', 'password_change', 'inventory_view', 'technicians_view',
                               'fleet_view_granted']),
    ('technician', 'in_house',   array['jobs_mine', 'jobs_execute']),
    ('technician', 'contractor', array['jobs_mine', 'jobs_execute']),
    ('support_grant', 'support_grant', array['fleet_view', 'payments_view', 'devices_view'])
) as s(k, r, p);
drop table identity.staff_permissions;
drop table tenancy.role_permissions;

alter table identity.users drop constraint users_check;
alter table identity.users drop constraint users_staff_role_check;
alter table identity.users
    add constraint users_staff_role_check
        check (staff_role in ('super', 'ops', 'finance', 'support', 'in_house', 'contractor'));
alter table identity.users
    add constraint users_role_by_kind check (
        (kind = 'staff' and staff_role in ('super', 'ops', 'finance', 'support'))
        or (kind = 'technician' and staff_role in ('in_house', 'contractor'))
        or (kind = 'owner_user' and staff_role is null));
alter table identity.users
    add column cooling_until timestamptz,
    add column password_hash text check (length(password_hash) between 20 and 512),
    add column totp_secret_enc bytea check (length(totp_secret_enc) between 16 and 256),
    add column totp_last_counter bigint not null default -1,
    add column staff_locked_until timestamptz;
create index users_by_kind_status on identity.users(kind, status, created_at desc);

create table identity.otp_state(
    phone text primary key check (phone ~ '^[+]254[0-9]{9}$'),
    code_hash text check (code_hash ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz,
    wrong integer not null default 0 check (wrong >= 0),
    locked_until timestamptz,
    updated_at timestamptz not null default now()
);

create table identity.login_events(
    id bigint generated always as identity primary key,
    at timestamptz not null default now(),
    kind text not null check (kind in ('otp_issue', 'otp_verify', 'session_create', 'refresh', 'staff_password',
                                       'staff_totp', 'stepup', 'phone_change')),
    outcome text not null check (length(outcome) between 1 and 32),
    user_id uuid,
    phone_last3 text check (length(phone_last3) <= 3),
    ip text check (length(ip) <= 64),
    user_agent text check (length(user_agent) <= 512),
    meta jsonb not null default '{}'::jsonb
);
create index login_events_by_user on identity.login_events(user_id, kind, at) where user_id is not null;
create index login_events_by_ip on identity.login_events(ip, at);
create index login_events_by_at on identity.login_events using brin(at);

create table identity.rate_limit_hits(
    key text not null check (length(key) between 1 and 200),
    at timestamptz not null default now()
);
create index rate_limit_hits_by_key on identity.rate_limit_hits(key, at);

create table identity.budget_hits(
    principal uuid not null,
    day date not null,
    count integer not null default 0 check (count >= 0),
    primary key (principal, day)
);

create table identity.devices(
    id uuid primary key,
    user_id uuid not null references identity.users(id),
    secret_hash text not null check (secret_hash ~ '^[0-9a-f]{64}$'),
    name text not null check (length(name) between 1 and 60),
    platform text not null check (platform in ('android', 'ios')),
    status text not null default 'active' check (status in ('active', 'pending', 'locked')),
    created_at timestamptz not null default now(),
    approved_at timestamptz
);
create index devices_by_user on identity.devices(user_id, status);

create table identity.sessions(
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references identity.users(id),
    kind text not null check (kind in ('web', 'mobile', 'staff')),
    token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
    refresh_hash text not null unique check (refresh_hash ~ '^[0-9a-f]{64}$'),
    previous_refresh_hash text check (previous_refresh_hash ~ '^[0-9a-f]{64}$'),
    access_expires_at timestamptz not null,
    idle_seconds integer not null check (idle_seconds between 60 and 7776000),
    absolute_expires_at timestamptz not null,
    device_id uuid references identity.devices(id),
    trusted boolean not null default false,
    ip text check (length(ip) <= 64),
    user_agent text check (length(user_agent) <= 512),
    created_at timestamptz not null default now(),
    last_seen timestamptz not null default now(),
    revoked_at timestamptz,
    check (kind <> 'mobile' or device_id is not null)
);
create index sessions_by_user on identity.sessions(user_id, created_at desc);
create index sessions_by_previous_refresh on identity.sessions(previous_refresh_hash) where previous_refresh_hash is not null;
create index sessions_by_device on identity.sessions(device_id) where device_id is not null and revoked_at is null;

create table identity.stepup_grants(
    session_id uuid primary key references identity.sessions(id) on delete cascade,
    until timestamptz not null,
    created_at timestamptz not null default now()
);

create table identity.stepup_codes(
    session_id uuid primary key references identity.sessions(id) on delete cascade,
    code_hash text check (code_hash ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz,
    wrong integer not null default 0 check (wrong >= 0),
    locked_until timestamptz,
    updated_at timestamptz not null default now()
);

create table identity.staff_logins_pending(
    token_hash text primary key check (token_hash ~ '^[0-9a-f]{64}$'),
    user_id uuid not null references identity.users(id),
    expires_at timestamptz not null
);
create index staff_logins_pending_by_user on identity.staff_logins_pending(user_id);

create table identity.phone_changes(
    user_id uuid primary key references identity.users(id),
    new_phone text not null check (new_phone ~ '^[+]254[0-9]{9}$'),
    code_hash text not null check (code_hash ~ '^[0-9a-f]{64}$'),
    expires_at timestamptz not null,
    wrong integer not null default 0 check (wrong >= 0),
    locked_until timestamptz,
    updated_at timestamptz not null default now()
);

create table tenancy.support_grants(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    granted_by uuid not null references identity.users(id),
    until timestamptz not null,
    ended_at timestamptz,
    created_at timestamptz not null default now()
);
create unique index support_grants_one_active on tenancy.support_grants(tenant_id) where ended_at is null;
alter table tenancy.support_grants enable row level security;
alter table tenancy.support_grants force row level security;

create table tenancy.invites(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    phone text not null check (phone ~ '^[+]254[0-9]{9}$'),
    role text not null check (role in ('manager', 'viewer', 'member')),
    vehicle_scope text[],
    token_hash text not null unique check (token_hash ~ '^[0-9a-f]{64}$'),
    invited_by uuid not null references identity.users(id),
    expires_at timestamptz not null,
    accepted_at timestamptz,
    accepted_by uuid references identity.users(id),
    revoked_at timestamptz,
    created_at timestamptz not null default now()
);
create unique index invites_one_open on tenancy.invites(tenant_id, phone) where accepted_at is null and revoked_at is null;
alter table tenancy.invites enable row level security;
alter table tenancy.invites force row level security;

create table tenancy.ownership_transfers(
    id uuid primary key default gen_random_uuid(),
    tenant_id uuid not null references tenancy.tenants(id),
    from_user uuid not null references identity.users(id),
    to_user uuid not null references identity.users(id),
    status text not null default 'started'
        check (status in ('started', 'accepted', 'confirmed', 'completed', 'cancelled')),
    started_at timestamptz not null default now(),
    accepted_at timestamptz,
    confirmed_by uuid references identity.users(id),
    confirmed_at timestamptz,
    completed_at timestamptz,
    cancelled_at timestamptz,
    expires_at timestamptz not null default now() + interval '7 days',
    check (from_user <> to_user)
);
create unique index transfers_one_open on tenancy.ownership_transfers(tenant_id)
    where status in ('started', 'accepted', 'confirmed');
create index transfers_by_tenant on tenancy.ownership_transfers(tenant_id, started_at desc);
alter table tenancy.ownership_transfers enable row level security;
alter table tenancy.ownership_transfers force row level security;
