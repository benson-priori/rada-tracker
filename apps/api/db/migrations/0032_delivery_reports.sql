-- alerts: SMS delivery reports (DB-20). A sent notification remembers the provider's id for its message, and every
-- report the provider posts is kept by that id whether or not a notification has it yet, so a report that beats its
-- mark is matched by the join when the mark lands and nothing is updated twice.
-- The ref is on a notification only when it was sent, both parts or neither, and once per provider: a second
-- notification with the same ref is a provider fault and keeps no ref (alerts.notification_mark).
-- delivery_reports is platform-wide, with no tenant column, because the provider posts every report of the account
-- to one URL, OTP ones included, and an OTP is no tenant's; like alerts.sms_days it is reached only through
-- procedures. It holds no phone number and no provider prose: a state, and a failure reason from the adapters'
-- closed vocabulary. It stays small (the day's SMS cap, kept 7 days unless a notification matches), so the prune
-- scans it.
alter table alerts.notifications
    add column provider text check (provider ~ '^[a-z][a-z0-9_]{0,31}$'),
    add column provider_ref text check (provider_ref ~ '^[A-Za-z0-9_.:-]{1,100}$');
alter table alerts.notifications add constraint notifications_ref_whole
    check ((provider is null) = (provider_ref is null));
alter table alerts.notifications add constraint notifications_ref_only_sent
    check (provider_ref is null or status = 'sent');
create unique index notifications_provider_ref on alerts.notifications(provider, provider_ref)
    where provider_ref is not null;

create table alerts.delivery_reports(
    provider text not null check (provider ~ '^[a-z][a-z0-9_]{0,31}$'),
    provider_ref text not null check (provider_ref ~ '^[A-Za-z0-9_.:-]{1,100}$'),
    state text not null check (state in ('delivered', 'failed', 'unknown')),
    failure_reason text check (failure_reason ~ '^[a-z][a-z0-9_]{0,63}$'),
    state_at timestamptz not null default now(),
    first_at timestamptz not null default now(),
    last_at timestamptz not null default now(),
    reports integer not null default 1 check (reports >= 1),
    primary key (provider, provider_ref),
    check (failure_reason is null or state = 'failed')
);
