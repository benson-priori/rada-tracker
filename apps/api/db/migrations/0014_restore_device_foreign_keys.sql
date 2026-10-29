-- Put back the two foreign keys migration 0010 dropped. 0010 was the wrong conclusion from a right observation.
-- The observation: PostgreSQL refuses to validate a foreign key whose referenced table is subject to row level
-- security for the restoring role, so a restore as rada_owner silently loses the constraint.
-- Why the conclusion was wrong: the referenced table does not have to be devices.devices. Every tenant-owned
-- table carries force row level security, so the rule "no foreign key may reference a forced-RLS table" forbids
-- referential integrity between tenant tables altogether, which the fleet module proved the moment it added
-- vehicle_payment_targets -> vehicles, vehicle_devices -> vehicles and zones -> zone_sets. Giving up foreign keys
-- across a schema that moves money is a far worse trade than requiring the restore to run as a role that
-- bypasses RLS, which is what the restore drill already does (ops confirmed: no --role, the connecting admin).
-- The requirement moved to where it belongs: docs/adr/0025, db/REVIEW.md and the ops restore runbook, whose
-- first check is that the restore role bypasses RLS. The drill compares the restored foreign keys against the
-- dump's table of contents, so a restore that loses one fails loudly instead of quietly.
alter table devices.commands
    add constraint commands_imei_fkey foreign key (imei) references devices.devices(imei);
alter table telemetry.latest
    add constraint latest_imei_fkey foreign key (imei) references devices.devices(imei);
