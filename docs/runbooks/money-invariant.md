# Money invariant mismatch

Alert 10 pages when any check that `payments.job_invariants` returns fails:
`min by (name) (rada_payments_invariant_ok) == 0`. The worker runs the job every 15 minutes
(`worker_invariants_interval_seconds`, 900 s) and sets one series per check name, 1 while it holds and 0 when it
fails. The rule has no name filter, so a check db adds pages from its first run. A check the runbook does not name
fails `tests/ops/test_payments_alert_routes.py`. Rule 38 pages if the job itself stops running. It is an internal
alert: it goes to the developer, never to a customer (plan 6.4).

## Symptoms

- `rada_payments_invariant_ok{name="..."}` is 0, and the worker logs `payments.invariant_failed` with the check's
  name (the detail stays in the database).
- Hesabu or report totals that do not add up, or an owner reporting a payment Rada does not show.

## First checks

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
journalctl -u rada-worker -n 200 --no-pager -o cat | jq -c 'select(.event=="payments.invariant_failed")' | tail -5
psql "$RADA_DB_WORKER_DSN" -c "select * from payments.job_invariants();"
```

With no argument the job judges yesterday's operating day, because today's money is still arriving. Pass a day
(`payments.job_invariants('2026-10-27')`) to judge another one. Write down the name, the day and the detail before
you touch anything.

## Which check

| Check | What failed | Section |
|---|---|---|
| `inbox_accounted` | an inbox row of the day never reached a terminal state | A |
| `trans_ids_match` | the day's distinct accepted TransIDs and its payments differ in number | B |
| `trip_totals` | a trip's `taken_cents` is not the sum of its matched and assigned payments | B |
| `inbox_stuck` | an inbox row has waited over 15 minutes in `new` or `parsed` | A |
| `pending_overdue` | a payment has been pending over 25 hours | A |
| `vehicle_day_totals` | a vehicle-day's rollup differs from its closed trips | C |

## A. The pipeline is behind (`inbox_accounted`, `inbox_stuck`, `pending_overdue`)

The common, benign case: the worker is lagging, or one message fails to parse.

1. Follow `docs/runbooks/worker-backlog.md`. Once the backlog drains, run the job again and confirm it is green.
2. If a parse is failing, the message stays in the inbox and is retried until the parser handles it. Read the error
   in Sentry, fix the parser forward, deploy, and let it retry. Do not delete the message.
3. `pending_overdue` alone means the matcher's expiry is not running: check that `payments.*` jobs are on and that
   rule 38 is quiet.

## B. The money disagrees (`trans_ids_match`, `trip_totals`)

Stop and treat it as an incident.
- Do not "correct" rows by hand. Every state change belongs to a procedure with an audit row.
- Collect the evidence: the tenant, the day, the `TransID` values involved, the audit rows for them.
- File it for db (`docs/handoffs/requests-to-db.md`) and app, with the exact ids. A money invariant breaking is
  the highest-priority bug class in the product.
- Tell the user the same day, with what is affected and what is not.
- For a reversal or a duplicate: a reversed payment should re-flag its trip exactly once, and a duplicate
  `TransID` should credit once. The nightly reversal watch and the `TransID` unique key are the controls to check.

## C. The rollup is out of step (`vehicle_day_totals`, since 0035)

`trips.vehicle_days` holds each vehicle-day's closed trips, summed by a trigger on `trips.trips`. Hesabu's M-Pesa
figure and every report read it, so an owner sees wrong money while this fails. The detail names the day and how
many vehicle-days differ.
- **Likely causes:** the trigger did not fire (a restore or a load with `session_replication_role = replica`, or
  triggers disabled), or something wrote `trips.vehicle_days` directly. No procedure does.
- **Fix:** db rebuilds that day from `trips.trips` with the migration's backfill statement. The trips are the
  source of truth. Never edit `trips.vehicle_days` by hand.
- Then run the job for the day before and the day after as well, because the check judges one day per call.
- If nothing explains it, treat it as section B.

## What must never be done

- No `update` or `delete` on payments, inbox rows, the audit log or the rollup by hand. There is no application
  path for it, and no process role has the privilege.
- No manual assignment of a payment to a trip to make the numbers add up. Manual assignment is a product
  feature with its own audit trail; using it to hide an invariant failure destroys the evidence.
- No silencing the alert. If the cause is understood and benign, say so on the board with the day and the ids.

## Verification

`select * from payments.job_invariants('<day>');` is all `ok` for the day, the series is back to 1 after the
worker's next run, and the day's hesabu totals match what the owner sees.

## Follow-up

- Every real mismatch gets a regression test that reproduces it before the fix ships.
- Record the window in which the figures were wrong; any owner who acted on them is told.
