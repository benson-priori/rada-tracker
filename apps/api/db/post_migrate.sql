-- Applied by the migrator after every migration and repeatable apply, as rada_owner. Must be idempotent.
select core.assert_rada_owned();
select telemetry.job_ensure_partitions(3);
select devices.scrub_command_secrets();
-- After a restore the rebase may rewrite millions of events; it holds no lock appends need, so it may take its time.
set local statement_timeout = 0;
select core.events_rebase();
