-- Owner app alerts (lane L2, 2026-11-24): the alert rules' thresholds become staff data, a member may turn alert
-- kinds off for themselves, and idle_at_terminus gets its wording.
--  1. alerts.settings, the staff settings row, gains the thresholds of tracker_silent and idle_at_terminus with
--     their own version, so a staff change is made over the version read (alerts.rules_set). The seed keeps the
--     worker's former defaults for tracker_silent (30 and 180 minutes); idle_at_terminus starts at twice the
--     terminus's usual wait, at least 30 minutes, once 10 waits over 28 days are known, between 05:00 and 20:00
--     Nairobi time. The defaults only seed the one row and are dropped.
--  2. alerts.switchable_kinds lists the kinds a member may turn off. A kind not in it (money, security, install and
--     billing notices) cannot be turned off.
--  3. alerts.member_muted holds one row per member and kind turned off; no row means on. Tenant-owned, with RLS like
--     every tenant table (policies/alerts.sql), and it goes with the membership.
--  4. tracker_silent alerts already raised get payload.since, the key the API reads, from payload.last_seen_at.
--  5. Open alerts of one kind are found by a partial index, for the jobs that resolve them.
--  6. The SMS wording of alert.idle_at_terminus; its catalogue entry is in rada.adapters.sms.wording.
select set_config('app.bypass_rls', 'on', true);

alter table alerts.settings
    add column rules_version integer not null default 1 check (rules_version >= 1),
    add column tracker_silent_minutes integer not null default 30 check (tracker_silent_minutes between 10 and 1440),
    add column tracker_parked_minutes integer not null default 180 check (tracker_parked_minutes between 10 and 1440),
    add column idle_factor_pct integer not null default 200 check (idle_factor_pct between 100 and 1000),
    add column idle_min_minutes integer not null default 30 check (idle_min_minutes between 5 and 600),
    add column idle_min_samples integer not null default 10 check (idle_min_samples between 3 and 1000),
    add column idle_lookback_days integer not null default 28 check (idle_lookback_days between 7 and 90),
    add column idle_day_start time not null default '05:00',
    add column idle_day_end time not null default '20:00',
    add column rules_updated_at timestamptz not null default now(),
    add column rules_updated_by uuid references identity.users(id),
    add constraint settings_parked_not_shorter check (tracker_parked_minutes >= tracker_silent_minutes),
    add constraint settings_idle_day_ordered check (idle_day_start < idle_day_end);
alter table alerts.settings
    alter column rules_version drop default,
    alter column tracker_silent_minutes drop default,
    alter column tracker_parked_minutes drop default,
    alter column idle_factor_pct drop default,
    alter column idle_min_minutes drop default,
    alter column idle_min_samples drop default,
    alter column idle_lookback_days drop default,
    alter column idle_day_start drop default,
    alter column idle_day_end drop default,
    alter column rules_updated_at drop default;

create table alerts.switchable_kinds(
    kind text primary key check (kind ~ '^[a-z_.]{1,34}$'),
    sort smallint not null unique check (sort >= 1)
);
insert into alerts.switchable_kinds(kind, sort) values ('idle_at_terminus', 1), ('tracker_silent', 2);

create table alerts.member_muted(
    tenant_id uuid not null,
    user_id uuid not null,
    kind text not null references alerts.switchable_kinds(kind),
    muted_at timestamptz not null default now(),
    primary key (tenant_id, user_id, kind),
    foreign key (tenant_id, user_id) references tenancy.memberships(tenant_id, user_id) on delete cascade
);
alter table alerts.member_muted enable row level security;
alter table alerts.member_muted force row level security;

update alerts.alerts a set payload = a.payload || jsonb_build_object('since', a.payload -> 'last_seen_at')
where a.kind = 'tracker_silent' and a.payload ? 'last_seen_at' and not a.payload ? 'since';

create index alerts_open_by_kind on alerts.alerts(kind, raised_at) where status <> 'resolved';

insert into core.sms_wordings(key, guarded, body) values
    ('alert.idle_at_terminus', false, 'Rada: {title}. {body}');

insert into core.sms_wording_versions(key, version, body, updated_by, updated_at)
select w.key, w.version, w.body, w.updated_by, w.updated_at from core.sms_wordings w
where w.key = 'alert.idle_at_terminus';
