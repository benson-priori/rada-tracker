# Canary failure

Alert 16. The canary drives a synthetic tracker (and later a sandbox payment) through the production code
path every five minutes with the canary tenant's IMEI, and asserts that each step completes inside the time
budget. A canary failure means a customer-visible path is broken, usually before any customer has noticed.

## Symptoms

- healthchecks `canary` check down or missed.
- `radactl canary run` exits 1 with a line like
  `canary FAILED in 4.1s: connect=ok, positions=fail(RuntimeError: ACK count 0 differs from 3 records sent)`.

## First checks

```
ssh root@100.119.171.20
systemctl status rada-canary.timer rada-canary.service --no-pager
journalctl -u rada-canary -n 40 --no-pager -o cat | jq -c 'select(.msg|test("canary"))'
/opt/rada/current/.venv/bin/radactl canary run
```

The step that failed names the subsystem:

| Failed step | Meaning | Go to |
|---|---|---|
| `connect` | the listener refused the handshake or nothing listens | `docs/runbooks/listener-down.md`; also check the canary IMEI is still in stock and not retired |
| `positions` | the listener accepted but did not ACK: ingest is failing | `docs/runbooks/listener-down.md` section B |
| `trip_closed` | the worker is behind or the trip engine changed behaviour | `docs/runbooks/worker-backlog.md` |
| `payment_matched` | the payment source or matcher is broken | `docs/runbooks/daraja-outage.md` |
| `skipped` | that subsystem is not deployed yet; not a failure | nothing |
| time budget exhausted | everything works but too slowly | check ACK latency and database load |

## Fix

The canary is a detector, not a thing to fix: repair the subsystem it named, then make the canary green. Two
canary-specific causes to rule out first:

| Cause | Fix |
|---|---|
| `RADA_CANARY_IMEI` unset or the device was retired | set it in `/etc/rada/env`; `radactl devices list --actor <your staff id>` and re-add to stock |
| the canary tenant's data was cleaned up | re-seed the canary tenant; it must never be a real tenant |
| the canary itself is at fault (its own bug) | `pytest -q tests/ops/test_canary.py` locally; the canary runs against a real listener in that suite |

Never silence the canary by deleting its check. If it must be paused, pause it in healthchecks.io with a
reason and a date, and say so on the board.

## Verification

```
/opt/rada/current/.venv/bin/radactl canary run
systemctl list-timers rada-canary.timer --no-pager
```
`canary ok` and the next elapse within five minutes; the healthchecks check back up.

## Follow-up

- A canary failure that no alert rule would have caught on its own means the metric or alert is missing: add
  it to `docs/ops/alerts.md` the same day.
- A canary that was green while a real path was broken means the canary is too shallow: add the step it
  missed (`Canary.add_step`).
