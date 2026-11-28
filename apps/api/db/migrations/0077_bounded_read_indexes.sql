-- Two reads walked a table from its oldest row because the column they filter on carries no btree.
-- identity.login_events has a BRIN on at, which cannot order and rechecks a whole range per hit, so
-- identity.login_events_since('at > since order by id limit n') read the table from the start and sorted what it
-- found: 16,283 blocks and 158 ms to return 29 rows out of 200,000. (at, id) bounds the scan and feeds the limit.
-- telemetry.positions holds source in no index, so a device's legacy fixes could only be counted by fetching every
-- heap row of its history, and the first-legacy minimum walked that history before raising from_before_first_legacy
-- for a device that never had an import. The index is partial on the legacy rows deliberately: they stop arriving
-- once a fleet's import is done, while native fixes are nearly the whole table and land every few seconds, so
-- indexing those would tax every ingest for a read no one makes.
-- positions is partitioned by month, so its index is created on ONLY the parent - one catalogue row, no scan, no
-- lock on the partitions the listener is writing - and attached per partition. The DEFAULT partition is attached
-- here. The monthly partitions that already exist must be built with CREATE INDEX CONCURRENTLY out of band,
-- because this migration runs inside one transaction and a concurrent build cannot; until the last of them is
-- attached the parent index stays invalid and the planner ignores it, so that step is required, not optional:
-- docs/runbooks/db-partition-maintenance.md. A partition created after this inherits and attaches the index on its
-- own, which is why a fresh build and every future month come out valid with no further work.
create index login_events_by_at_id on identity.login_events(at, id);

create index positions_legacy_first on only telemetry.positions(imei, time) where source = 'legacy';
create index positions_default_legacy_first on telemetry.positions_default(imei, time) where source = 'legacy';
alter index telemetry.positions_legacy_first attach partition telemetry.positions_default_legacy_first;
