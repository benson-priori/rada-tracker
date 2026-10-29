# Drills

Plan section 12 and ops README must-be-true items 2 to 6. A mitigation that has never been exercised is a
hypothesis. Each drill has a hypothesis, a blast radius, a rollback and a recorded result. Nothing here runs
against a shared or production host unless the row says so and the user has agreed to that run.

## Rules

- Steady state first: note the metric or output you expect before injecting anything.
- Smallest blast radius that still tests the mechanism; localhost or a throwaway droplet by default.
- An abort path that takes under 30 seconds, written down before starting.
- One variable at a time.
- Every run appends a row to the log at the bottom, pass or fail, with the elapsed time and what surprised you.

## The drills

### D1 Kill the listener (trackers buffer, nothing is lost)

Hypothesis: with the listener stopped, trackers hold records in flash and replay them on reconnect; the
duplicate-dedupe in `telemetry.ingest_batch` means no double rows.
Where: localhost with the canary tracker, then the test-drive droplet with one real tracker.
How: `radactl canary run` to confirm green, stop the listener for 10 minutes, start it, run the canary again
and compare `rada_listener_duplicate_records_total` and the position count for the window.
Abort: start the listener.
Pass: no gap in positions beyond the stop window, duplicates counted not inserted, no error in the journal.

### D2 Fill the disk to 80 % (alert fires, nothing corrupts)

Hypothesis: the disk alert fires at 70 % and the listener stops ACKing rather than losing data.
Where: a throwaway droplet only. Never on the shared droplet, never on the managed database.
How: `fallocate -l <size> /var/tmp/ballast` in steps to 80 %, watch alert 18, then remove the ballast.
Abort: `rm /var/tmp/ballast`.
Pass: alert within 10 minutes, listener still consistent after the ballast is removed.

### D3 Stop PostgreSQL for two minutes (no ACK, clean resume)

Hypothesis: `ingest_batch` fails, the listener sends no ACK and drops the connection, the tracker resends,
and after the database returns every record lands exactly once.
Where: localhost (`pg_ctl stop` on the 54329 instance from the user's own terminal), or the test-drive droplet.
How: canary green, stop Postgres, send a canary packet and watch it fail without an ACK, start Postgres, run
the canary again, compare counts.
Abort: start Postgres.
Pass: `rada_listener_internal_errors_total` increments, no position lost, no duplicate row.

### D4 Restore last night's dump (row counts and constraints match)

Why this drill exists, in one example from 2026-10-16: the first time it ran against a real database it failed,
and the cause was not the backup. PostgreSQL will not validate a foreign key whose referenced table is under
`force row level security` for the restoring role, so `pg_restore` logged the error, carried on, and left the
constraint out. A restored Rada backup came back with 22 of its 24 foreign keys and would have passed any
row-count check. Nothing except a drilled restore would have found that before a real recovery. The schema no
longer has those two constraints (migration 0010) and a pgTAP guard refuses new ones, which is a reason to keep
checking rather than to stop.

Hypothesis: the newest encrypted dump restores into a throwaway database, every relation's row count equals
the manifest written at dump time, and the restored copy has every foreign key the dump declares.
Where: localhost against `rada_test`, and monthly on the droplet against the live cluster.
How: `radactl ops backup --dir .local/backups --no-upload` then `radactl ops restore-drill --dir .local/backups`.
Abort: the drill drops its database itself; `--keep` to inspect a failure.
Pass: `restore drill ok` with the relation count, the restored foreign keys equal to the dump's own table of
contents, and the drill database gone afterwards. Before a real restore, check whether the restoring role can
validate constraints at all (`docs/runbooks/restore.md`, first section).

### D5 Canary failure pages within five minutes

Hypothesis: a broken ingest path is detected by the canary and pages before a customer notices.
Where: localhost, then the droplet.
How: stop the listener (or point the canary at a closed port), let the timer fire, confirm the healthchecks
`canary` check goes down and the page arrives.
Abort: start the listener, ping the check.
Pass: page within 10 minutes of the first failed run.

### D6 Deploy, fail the readiness gate, roll back automatically

Hypothesis: a release that starts but is not ready is rolled back by `deploy.sh` without human action.
Where: the deploy harness (`deploy/tests/deploy_harness.sh`, stubbed systemd) and then a throwaway droplet.
How: deploy a release whose `/readyz` fails (a deliberately wrong database DSN in the env file), watch the
gate time out, confirm the previous release or the legacy unit is serving again.
Abort: `deploy.sh rollback`.
Pass: exit 1, previous release current, port 5027 listening.

### D7 Rebuild the droplet from scratch, timed

Hypothesis: `bootstrap-droplet.sh` plus `deploy.sh` plus a restore brings a fresh Ubuntu image to first ACK
in under 60 minutes, with no step taken from memory.
Where: a throwaway droplet created for the drill and destroyed afterwards.
How: create the droplet, copy the env file from the break-glass kit, run the bootstrap, deploy, restore the
newest dump into the local or managed database, point the canary tracker at it, time to first ACK.
Abort: destroy the droplet.
Pass: under 60 minutes, and every manual step that was needed is added to the bootstrap or the runbook.

### D8 Break-glass rehearsal (the second person, alone)

Hypothesis: the second person can reach the droplet, roll back a release and restore a backup using only the
kit and the runbooks, without contacting the developer.
Where: the throwaway droplet from D7.
How: hand over the kit, watch without helping, note every question they had to ask.
Abort: the developer takes over.
Pass: rollback and restore completed; every question answered becomes a line in a runbook.

### D9 SIM-swap takeover (security track owns the controls)

Hypothesis: a phone-number change blocks till changes and ownership transfer for 24 hours, and the old number
is notified.
Where: localhost against the security track's identity module when it ships.
How: `docs/security/` test suite plus a manual walk-through of the runbook.
Pass: the cooling period holds and the audit trail shows every step.

## Log

| Date | Drill | Where | Result | Elapsed | Notes |
|---|---|---|---|---|---|
| | | | | | |

Nothing has been drilled yet. The first live exercise is the test drive in
`docs/runbooks/first-test-drive.md`, which is D1 and D6 on a real host; record it here on the day.
