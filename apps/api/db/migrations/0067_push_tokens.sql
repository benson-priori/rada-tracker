-- Push tokens: one Expo push token per registered mobile device, and push as a notification channel beside SMS.
-- A token names an app install, so a token set for one device is taken from any other device first: a phone handed
-- to a new user never receives the old user's alerts. A token is a destination like a phone number, so
-- notifications never store it; a push row keeps the device it went to, so a receipt can disable that token.
create table identity.push_tokens(
    device_id uuid primary key references identity.devices(id) on delete cascade,
    token text not null unique check (token ~ '^Expo(nent)?PushToken\[[A-Za-z0-9_-]{1,64}\]$'),
    set_at timestamptz not null default now(),
    disabled_at timestamptz,
    disabled_reason text check (disabled_reason ~ '^[a-z][a-z0-9_]{0,63}$'),
    check ((disabled_at is null) = (disabled_reason is null))
);

alter table alerts.notifications drop constraint notifications_channel_check;
alter table alerts.notifications add constraint notifications_channel_check check (channel in ('sms', 'push'));
alter table alerts.notifications add column push_device_id uuid references identity.devices(id) on delete set null;
create index notifications_push_receipts on alerts.notifications(sent_at)
    where channel = 'push' and status = 'sent';
