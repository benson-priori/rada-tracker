-- identity and tenancy foundation: users, staff permissions, tenants, memberships, role permissions.
-- Week 2 adds credentials, sessions, invites, support grants and ownership transfers.
-- Functions created by rada_owner from now on are not executable by PUBLIC; db/grants.sql is the only grant path.
alter default privileges revoke execute on functions from public;

create table identity.users(
    id uuid primary key default gen_random_uuid(),
    kind text not null check (kind in ('owner_user', 'technician', 'staff')),
    phone text unique check (phone ~ '^[+][1-9][0-9]{7,14}$'),
    email text unique check (email = lower(email) and email ~ '^[^@[:space:]]+@[^@[:space:]]+$'),
    name text check (length(name) between 1 and 120),
    staff_role text check (staff_role in ('super', 'ops', 'finance', 'support')),
    status text not null default 'active' check (status in ('active', 'disabled')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    check ((kind = 'staff') = (staff_role is not null)),
    check (phone is not null or email is not null)
);

create table identity.staff_permissions(
    staff_role text not null check (staff_role in ('super', 'ops', 'finance', 'support')),
    perm text not null check (perm ~ '^[a-z_]{3,40}$'),
    primary key (staff_role, perm)
);
insert into identity.staff_permissions(staff_role, perm)
select r, unnest(p) from (values
    ('super',   array['staff_edit', 'tenants_view', 'tenants_edit', 'devices_view', 'devices_edit', 'installs_view',
                      'installs_edit', 'technicians_edit', 'packages_edit', 'billing_view', 'billing_edit', 'audit_view',
                      'support_access']),
    ('ops',     array['tenants_view', 'tenants_edit', 'devices_view', 'devices_edit', 'installs_view', 'installs_edit',
                      'technicians_edit', 'audit_view']),
    ('finance', array['tenants_view', 'billing_view', 'billing_edit', 'audit_view']),
    ('support', array['tenants_view', 'devices_view', 'installs_view', 'audit_view', 'support_access'])
) as s(r, p);

insert into identity.users(id, kind, email, name, staff_role)
values ('00000000-0000-4000-8000-000000000001', 'staff', 'bootstrap@rada.invalid', 'radactl bootstrap', 'super');

create table tenancy.tenants(
    id uuid primary key default gen_random_uuid(),
    kind text not null check (kind in ('sacco', 'group', 'owner')),
    name text not null check (length(name) between 1 and 120),
    status text not null default 'active' check (status in ('active', 'suspended', 'closed')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table tenancy.memberships(
    tenant_id uuid not null references tenancy.tenants(id),
    user_id uuid not null references identity.users(id),
    role text not null check (role in ('owner', 'manager', 'viewer', 'member')),
    vehicle_scope text[],
    status text not null default 'active' check (status in ('active', 'removed')),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    primary key (tenant_id, user_id)
);
create unique index memberships_one_owner on tenancy.memberships(tenant_id) where role = 'owner' and status = 'active';
create index memberships_by_user on tenancy.memberships(user_id) where status = 'active';
alter table tenancy.memberships enable row level security;
alter table tenancy.memberships force row level security;

create table tenancy.role_permissions(
    role text not null check (role in ('owner', 'manager', 'viewer', 'member')),
    perm text not null check (perm ~ '^[a-z_]{3,40}$'),
    primary key (role, perm)
);
insert into tenancy.role_permissions(role, perm)
select r, unnest(p) from (values
    ('owner',   array['tenant_view', 'tenant_edit', 'members_view', 'members_edit', 'vehicles_view', 'vehicles_edit',
                      'devices_view', 'commands_send', 'trips_view', 'money_view', 'money_edit', 'alerts_view',
                      'reports_view', 'audit_view', 'billing_view', 'billing_edit']),
    ('manager', array['tenant_view', 'members_view', 'vehicles_view', 'vehicles_edit', 'devices_view', 'commands_send',
                      'trips_view', 'money_view', 'money_edit', 'alerts_view', 'reports_view', 'audit_view']),
    ('viewer',  array['tenant_view', 'vehicles_view', 'devices_view', 'trips_view', 'money_view', 'alerts_view',
                      'reports_view']),
    ('member',  array['vehicles_view', 'devices_view', 'trips_view', 'money_view', 'alerts_view', 'reports_view'])
) as s(r, p);
