# Canary failure

Alert 16. The canary drives a synthetic tracker through the production listener every five minutes and asserts
that each step completes inside the time budget. A canary failure means a customer-visible path is broken, usually
before any customer has noticed.

Three rules keep the canary from touching customers:

- **Its tracker is a test IMEI.** `RADA_CANARY_IMEI` must start with `00`, the GSMA reporting body kept for test
  IMEIs, which no Teltonika tracker carries. The listener accepts any tracker in inventory, fitted or not, so a real
  tracker's IMEI would put the canary's made-up positions on a customer's vehicle, its trips and its alerts.
  `radactl canary run` and `radactl ops env-check` refuse any other IMEI. The device stays in stock, never fitted to
  a vehicle, so no alert (and no SMS) can be raised for it.
- **Its payment step never runs in production.** Rada sends no money (no STK push, no B2C), so a synthetic payment's
  only harm is being booked as real: credited, receipted and texted. `payment_matched` runs only where
  `RADA_PAYMENT_SOURCES=fake` and `RADA_SMS_GATEWAY=fake`, and production refuses the fake payment source. The import
  contract "The canary has no code path to a payment or an SMS" keeps the payment and SMS adapters out of the module.
- **Its trip step builds no trip.** `trip_closed` sends a short drive between two made-up termini (a stand, a run
  east a little longer than `confirm_travel_m`, a stand longer than the arrival stay), reads the positions back with
  the worker's role through `telemetry.positions_since`, and runs engines v2 and v3 on them inside the canary, on
  `trips.thresholds_active`. It writes nothing but those positions: its database connection is read only
  (`default_transaction_read_only`), and the engines get no database handle. The worker never reads them, because it builds trips only for fitted
  vehicles (`trips.engine_work_list`), so no trip, alert, SMS or push can follow. The step proves the positions are
  stored and readable as the worker reads them, and that the deployed engines close a plain run on the live
  thresholds. That the worker's loop runs is for worker-heartbeat and `trips.job_engine_behind` to show.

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
| `trip_closed` | `drive positions not readable`: ingest dropped the drive, or the canary's tracker is quarantined | `docs/runbooks/listener-down.md` section B |
| `trip_closed` | `engine vN made ...`: the deployed engine no longer closes a plain run on the thresholds in force | the last change to the trip thresholds (staff panel), else the last trips release; not `worker-backlog.md`, as the worker never reads the canary's positions |
| `payment_matched` | the payment source or matcher is broken | `docs/runbooks/daraja-outage.md` |
| `skipped` | (payment) not built yet, or never runs in production; not a failure | nothing |
| time budget exhausted | everything works but too slowly | check ACK latency and database load |

## Fix

The canary is a detector, not a thing to fix: repair the subsystem it named, then make the canary green.
Canary-specific causes to rule out first:

| Cause | Fix |
|---|---|
| the unit shows `Skipped due to 'exec-condition'` | `RADA_CANARY_IMEI` is unset, so the canary is off by design; set it to the stock test IMEI, or disable the timer |
| `RADA_CANARY_IMEI must be a test IMEI` | the IMEI is a real tracker's; replace it with a `00` test IMEI, never a fitted tracker's |
| `connect` refused for the canary IMEI | the device is not in stock or was retired: `radactl devices add <imei> --model FMB150 --plate CANARY --actor <your staff id>` |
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
