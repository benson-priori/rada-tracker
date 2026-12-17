-- The tracker_silent alert says when the tracker lost power (the user's yes, 2026-12-17): alerts.settings gains
-- tracker_power_lost_volts, the outside power, in whole volts, under which the last report before a silence means the
-- tracker had lost the vehicle's power. Seeded at 6: a 24 V vehicle reads 23 to 28 V and a 12 V one stays over 6 V
-- even while it cranks, while a tracker on its own battery reads under 6 V. Staff change it with the other alert
-- rules (alerts.rules_set). The default only seeds the one row and is dropped. Alerts already raised keep their
-- wording.
alter table alerts.settings
    add column tracker_power_lost_volts integer not null default 6
        check (tracker_power_lost_volts between 1 and 20);
alter table alerts.settings
    alter column tracker_power_lost_volts drop default;
