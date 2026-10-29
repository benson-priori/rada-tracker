# Roll back a release

Pre-mortem 1 failure 4: a deploy passed the gate, the product was broken, and nobody but the developer could
undo it. This runbook is written so the second person can do it alone, from the break-glass kit.

One command does it:

```
ssh root@100.119.171.20
/opt/rada/current/deploy/deploy.sh rollback
```

It switches `/opt/rada/current` back to the previous release, reinstalls the unit files from that release,
restarts each unit and waits for readiness. With no previous Rada release recorded it re-enables the legacy
`fmb-listener` instead (`RADA_LEGACY_UNIT`) and checks port 5027. It is safe to run twice.

## When to roll back

Roll back first and diagnose afterwards when any of these is true after a deploy:

- Sentry shows a new issue first seen in the current release (alert 23).
- The canary is failing and was green before the deploy (alert 16).
- Ingest stopped or ACK latency jumped (alerts 1, 2, 4).
- Any error the developer cannot explain within ten minutes.

Do **not** roll back for a database-side problem (disk, cluster failover): the previous release has the same
schema expectations. Use `docs/runbooks/database-full.md` instead.

## First checks

```
deploy/deploy.sh health
ls -1dt /opt/rada/releases/* | head -5
readlink /opt/rada/current /opt/rada/previous
cat /opt/rada/current/apps/api/RELEASE
journalctl -u rada-listener -n 50 --no-pager -o cat | jq -c 'select(.level!="info")'
```

## The migration question

Migrations are forward-only and applied before the switch, so the previous release runs against the newer
schema. That is safe by design: a signature change ships as a new function name (`fn_v2`) and the old name is
dropped one release later (ADR-0013), so the previous release still finds the functions it calls.

It is **not** safe if the deploy that broke things also dropped an old function name. Check before assuming:

```
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_OWNER_DSN" -c "select path, applied_at from core.proc_versions order by applied_at desc limit 15"
psql "$RADA_DB_OWNER_DSN" -c "select version, name, applied_at from core.schema_migrations order by version desc limit 5"
```
If a function the previous release needs is gone, the rollback will fail its readiness gate and you will see
`undefined_function` in the journal. Then the options are, in order: deploy a fix forward, or restore
(`docs/runbooks/restore.md`) which is far more disruptive. Say on the board which you chose.

## If the rollback itself does not come up

```
journalctl -u rada-listener -n 100 --no-pager -o cat
/opt/rada/current/deploy/deploy.sh health
```

| Symptom | Do |
|---|---|
| previous release missing (pruned) | deploy an older ref explicitly: `deploy.sh <older-sha>` |
| env file changed with the bad deploy | restore `/etc/rada/env` from the break-glass kit, then roll back again |
| port 5027 held by the legacy unit | `systemctl disable --now fmb-listener`, then roll back again |
| nothing works and ingest is down | re-enable the legacy listener to keep collecting: `systemctl enable --now fmb-listener`; it writes to its own SQLite and JSONL and loses nothing of Rada's data |

## Verification

```
deploy/deploy.sh health
cat /opt/rada/current/apps/api/RELEASE
radactl canary run
journalctl -u rada-listener -o cat -f | jq -c 'select(.msg|test("ACK"))'
```
The release marker shows the older sha, every unit is ready, the canary is green and ACK lines are flowing.

## Follow-up

- Say on `docs/handoffs/BOARD.md` which release is current and why, so no session deploys over it blindly.
- The bad release stays in `/opt/rada/releases` for inspection until pruning removes it; copy the journal
  extract out first.
- A rollback that needed any step not written here means this runbook is incomplete: add the step today.
