-- Drop the two foreign keys that reference devices.devices, because a table under force row level security cannot
-- have its referencing constraints validated by a restore. PostgreSQL refuses the validation query outright
-- ("query would be affected by row-level security policy for table devices"), so pg_restore reports an error and
-- silently leaves the constraint out: a restored backup had 22 of 24 foreign keys. Setting app.bypass_rls does not
-- help; the refusal is unconditional, not a visibility filter. The invariant stays enforced where it already was:
-- devices.enqueue_command verifies the device before it queues a command, and telemetry.ingest_batch verifies it
-- once per batch before it writes telemetry.latest. ADR-0025 and db/REVIEW.md carry the rule, and
-- db/tests/core/conventions.sql fails on any new foreign key that points at a forced-RLS table.
alter table devices.commands drop constraint commands_imei_fkey;
alter table telemetry.latest drop constraint latest_imei_fkey;
