# Alerts: rules, thresholds and routing

Plan 6.8 names the alerts; this file is their operational contract. Rule 1 of the ops track: every critical
alert reaches two people and every alert has a runbook link. An alert without a runbook is deleted or
demoted, not tolerated.

## Routing

| Severity | Who | How | Escalation |
|---|---|---|---|
| Page | developer, second person | SMS and Telegram (developer), SMS (second person) | after 30 min unacknowledged, repeat every 30 min |
| Notify | developer | Telegram | none |
| Ticket | developer | email digest, daily | none |

Notification channels are configured in Grafana Cloud (contact points `developer-sms`, `developer-telegram`,
`second-person-sms`) and in healthchecks.io (same integrations). Nothing routes to a customer, ever: customer
facing alerts are the product's own SMS pipeline (plan 6.6), not this file.

Quiet hours: none for Page. The operating day is 03:00 to 03:00, and a listener that dies at 02:00 costs a
full morning of fares.

## Rules

Expressions are PromQL over the metrics in `docs/ops/metrics.md`. "Operating hours" means 05:00 to 22:00
Nairobi, which is 02:00 to 19:00 UTC.

| # | Alert | Condition | For | Severity | Runbook |
|---|---|---|---|---|---|
| 1 | Listener down | `listener-heartbeat` check missed, or `up{process="listener"} == 0` | 5 min | Page | `docs/runbooks/listener-down.md` |
| 2 | No packets in operating hours | `increase(rada_listener_records_total[10m]) == 0 and hour() >= 2 < 19` | 10 min | Page | `docs/runbooks/listener-down.md` |
| 3 | Restart loop | `changes(process_start_time_seconds{process=~"listener\|api\|worker"}[10m]) > 5` (Alloy names the scrape job `prometheus.scrape.rada`, so a `job=~"rada-.*"` selector matches nothing) | 0 min | Page | `docs/runbooks/listener-down.md` |
| 4 | ACK latency | `histogram_quantile(0.95, sum(rate(rada_listener_ack_seconds_bucket[5m])) by (le)) > 1` | 10 min | Notify | `docs/runbooks/listener-down.md` |
| 5 | Parse errors | `increase(rada_listener_parse_errors_total[15m]) > 20` | 0 min | Notify | `docs/runbooks/listener-down.md` |
| 6 | Internal errors (no ACK sent) | `increase(rada_listener_internal_errors_total[10m]) > 5` | 0 min | Page | `docs/runbooks/listener-down.md` |
| 7 | Outbox backlog | `max(rada_outbox_oldest_pending_seconds) > 60` (DB-11: the horizon is cluster-wide, so any long writer on the cluster stalls every consumer; was 300 s for 5 min) | 2 min | Page | `docs/runbooks/worker-backlog.md` |
| 8 | Worker stalled | `worker-heartbeat` missed | 5 min | Page | `docs/runbooks/worker-backlog.md` |
| 9 | Positions lag per vehicle | `rada_positions_lag_seconds > 3600` in operating hours | 15 min | Notify | `docs/runbooks/tracker-silent.md` |
| 10 | Invariant mismatch | `min by (name) (rada_payments_invariant_ok) == 0`: a payments invariant fails (set by `payments.job_invariants` every 15 min; rule 38 catches the job not running) | 0 min | Page | `docs/runbooks/money-invariant.md` |
| 11 | Payment feed lag | `rada_payment_feed_lag_seconds > 3600` per shortcode | 15 min | Page | `docs/runbooks/daraja-outage.md` |
| 12 | Inbox to matched slow | `histogram_quantile(0.95, sum(rate(rada_payment_inbox_to_matched_seconds_bucket[30m])) by (le)) > 300` | 15 min | Notify | `docs/runbooks/worker-backlog.md` |
| 13 | SMS failures | `increase(rada_sms_total{result="failed"}[15m]) > 10` | 0 min | Page | `docs/runbooks/sms-outage.md` |
| 14 | SMS budget 80 % | `increase(rada_sms_cost_cents_total[30d]) > 0.8 * <monthly budget cents>` | 0 min | Page | `docs/runbooks/sms-outage.md` |
| 15 | SMS volume anomaly | `increase(rada_sms_total[1h]) > 10 * <7-day hourly median>` | 0 min | Page | `docs/runbooks/sms-outage.md` |
| 16 | Canary failure | `canary` check fails or is missed | 0 min | Page | `docs/runbooks/canary-failure.md` |
| 17 | Database disk 70 % | DigitalOcean database alert policy | 5 min | Page | `docs/runbooks/database-full.md` |
| 18 | Droplet disk 70 % | `node_filesystem_avail_bytes / node_filesystem_size_bytes < 0.3` | 10 min | Page | `docs/runbooks/database-full.md` |
| 19 | Partition headroom | `min by (relation) (rada_telemetry_partition_months_ahead) < 2 or max by (relation) (rada_telemetry_default_partition_rows) > 0` | 1 h | Notify | `docs/runbooks/db-partition-maintenance.md` |
| 20 | Backup missing | `nightly-backup` check missed | grace 2 h | Page | `docs/runbooks/restore.md` |
| 21 | Restore drill failed | `restore-drill` fails or is missed | grace 2 days | Page | `docs/runbooks/restore.md` |
| 22 | Error rate spike | Sentry: new issue, or issue rate above 10 events in 5 min | 0 min | Page | `docs/runbooks/rollback.md` |
| 23 | New error after deploy | Sentry: first seen in the current release | 0 min | Page | `docs/runbooks/rollback.md` |
| 24 | Auth failure spike | `increase(rada_auth_failures_total[10m]) > 50` | 0 min | Notify | `docs/security/detection.md` |
| 25 | Denied responses spike | `increase(rada_http_denied_total[10m]) > 200` | 0 min | Notify | `docs/security/detection.md` |
| 26 | RLS denial | `increase(rada_rls_denials_total[1h]) > 0` | 0 min | Page | `docs/security/detection.md` |
| 27 | Adapter unhealthy | `/readyz` reports an adapter check failing | 5 min | Notify | the adapter's page under `docs/integrations/` |
| 28 | Certificate expiry | UptimeRobot SSL monitor under 14 days | 0 min | Notify | `docs/runbooks/rebuild-droplet.md` |
| 29 | Prepaid balance low | gateway balance below 20 % of a month's spend | 0 min | Page | `docs/ops/dependencies.md` |
| 30 | Break-glass credential used | SSH login as root from an unexpected address, or an audit row with the break-glass actor | 0 min | Page | `docs/runbooks/break-glass.md` |
| 31 | Geocoder unhealthy | canary `geocoder` step fails, or `/status` is not 0 | 10 min | Notify | `docs/ops/nominatim.md` |
| 32 | Map data stale | Nominatim `data_updated` older than three days | 1 h | Notify | `docs/ops/nominatim.md` |
| 33 | Records out of order | `increase(rada_listener_records_out_of_order_total[1h]) > 50` (a tracker sending its backlog newest first; its trips miss records) | 0 min | Notify | `docs/runbooks/commissioning.md` section 3b |
| 34 | OTP share of the SMS day | `sms-budget` check fails: OTP has used half the day's cents or messages, or the check cannot read `alerts.sms_budget_status` (DB-15) | 0 min | Page | `docs/runbooks/sms-outage.md` section E |
| 35 | Worker part down | `min by (loop) (rada_worker_loop_alive{process="worker"}) == 0`: a loop or job task has ended, or a loop has missed its heartbeat | 5 min | Page | `docs/runbooks/worker-backlog.md` section E |
| 36 | Worker loop failing | `increase(rada_worker_loop_failures_total[15m]) > 3` | 0 min | Notify | `docs/runbooks/worker-backlog.md` section E |
| 37 | Worker job failing | `increase(rada_job_runs_total{process="worker",result="fail"}[1h]) >= 3` | 0 min | Notify | `docs/runbooks/worker-backlog.md` section E |
| 38 | Money job overdue | `time() - rada_job_last_success_timestamp_seconds{job=~"payments\\..*\|core\\.outbox_backlog\|billing\\.job_invariants\|billing\\.job_apply_receipts"} > on (job) (1.1 * rada_job_interval_seconds + 600)`: one missed run plus 10 minutes, from the job's own schedule (`core.outbox_backlog` feeds rule 7, and `billing.job_invariants` rules 46 and 49, which go quiet on a stale gauge; `billing.job_apply_receipts` is what credits an owner who paid) | 0 min | Page | `docs/runbooks/worker-backlog.md` section E |
| 39 | Job overdue | the expression of rule 38 for every other worker job (a daily job is overdue after 26.4 h) | 0 min | Notify | `docs/runbooks/worker-backlog.md` section E |
| 40 | Outbox event parked | `max by (consumer) (rada_outbox_parked_events) > 0`: `parked` from `core.events_backlog()`, which survives a restart and clears once an operator unparks | 0 min | Notify | `docs/runbooks/worker-backlog.md` section B |
| 41 | Metrics pipeline silent | `absent_over_time(up{process="listener"}[10m])`: Alloy is down or cannot write, and every rule on a metric is blind | 0 min | Notify | `docs/ops/metrics.md` section Wiring |
| 42 | SMS sends of unknown outcome | `increase(rada_worker_items_total{process="worker",loop="sender",outcome="unknown"}[1h]) > 3`: the provider may have sent and charged them, so they are never resent | 0 min | Notify | `docs/runbooks/sms-outage.md` section F |
| 43 | Sender lost a claim | `increase(rada_worker_items_total{process="worker",loop="sender",outcome="fault_mark_lost"}[1h]) > 0`: a claim was lost during its send, so the lease is too short for the sends | 0 min | Notify | `docs/runbooks/sms-outage.md` section F |
| 44 | Sender database faults | `sum(increase(rada_worker_items_total{process="worker",loop="sender",outcome=~"fault_begin_send\|fault_mark"}[15m])) > 3`: `begin_send` or the mark failing on the database mid-send | 0 min | Notify | `docs/runbooks/sms-outage.md` section F |
| 45 | Trip engine refusing a vehicle | `increase(rada_worker_items_total{process="worker",loop="engine",outcome="failed"}[1h]) > 3`: the engine or `trips.engine_apply` refused a vehicle's batch; the runner sets the vehicle aside, but the refusal repeats at every attempt, so its trips stop and its fares stay `pending` | 0 min | Notify | `docs/runbooks/worker-backlog.md` section F |
| 46 | Billing figures broken | `max by (check) (rada_billing_invariant_failing{check=~"paid_mismatch\|net_mismatch\|receipt_overallocated\|period_chain_broken\|allocation_misplaced\|cut_credit_mismatch"}) > 0`: an invoice's paid or net figure disagrees with its allocations or lines, a receipt is spent beyond its amount or on another tenant's invoice, a cut period's credit notes differ from the floor, or a tenant's periods leave a gap or overlap | 0 min | Page | `docs/runbooks/billing-runs.md` section G |
| 47 | Billing work stuck | `max by (check) (rada_billing_invariant_failing{check!~"paid_mismatch\|net_mismatch\|receipt_overallocated\|period_chain_broken\|allocation_misplaced\|cut_credit_mismatch\|receipt_held_1d\|approval_pending_1d\|paybill_advertised_1h\|price_below_terms_7d\|invoice_extended_7d\|paybill_advertised_7d\|terms_lowered_7d\|features_added_7d\|statement_pull_late_30m\|receipt_off_over_ceiling_7d"}) > 0`: a period not issued by 06:00 on its start day, a payment not receipted or not verified, a duplicate confirmation that disagrees with its payment, a row set aside, a pause or reminder overdue, a vehicle unbilled, a day not reconciled, a statement line unmatched or in conflict, a staff member's solo movements above the bound, an invoice issued after its due date, a short skip around a period start, or in the last hour a price below its package's terms, a due date moved later, a package's terms lowered, a key added to a package, or an M-Pesa receipt above the adapter's ceiling made active while verification was off | 0 min | Notify | `docs/runbooks/billing-runs.md`, the section its check names |
| 48 | Billing staff work waiting | `max by (check) (rada_billing_invariant_failing{check=~"receipt_held_1d\|approval_pending_1d"}) > 0`: a receipt held, or an approval waiting, for over a day | 0 min | Ticket | `docs/runbooks/billing-runs.md` sections I and J |
| 49 | Billing paybill changed | `max(rada_billing_invariant_failing{check="paybill_advertised_1h"}) > 0`: the paybill that billing SMS name was advertised or withdrawn in the last hour; owners pay the number they are sent, so a wrong one sends their money elsewhere | 0 min | Page | `docs/runbooks/billing-runs.md` section O1 |
| 50 | Billing statement pull stalled | `max(rada_billing_invariant_failing{check="statement_pull_late_30m"}) > 0`: while M-Pesa verification is on, a listed paybill's statement has not been pulled through for over 30 minutes, so no M-Pesa receipt is verified and every owner paying by M-Pesa stays paused | 0 min | Page | `docs/runbooks/billing-runs.md` section L5 |
| 51 | Security alert reached no one | `increase(rada_worker_items_total{process="worker",loop="security_notice",outcome="unreached"}[1h]) > 0`: a security alert's text was accepted for no one, because no recipient had a phone on file or the provider refused every send, so the people who must act on it have not been told | 0 min | Notify | `docs/runbooks/security-notice.md` |
| 52 | Re-runs timing out | `increase(rada_worker_items_total{process="worker",loop="rerun",outcome="timeout"}[1h]) > 3`: more than 3 vehicle-day re-runs in an hour went over `RADA_WORKER_RERUN_DAY_BUDGET_SECONDS` (a day stays queued and is retried on a later pass, so one day that always times out counts each time and fires this alone); each is set aside, so its late records' trips and takings stay missing until it rebuilds | 0 min | Notify | `docs/runbooks/worker-backlog.md` G |
| 53 | Route learning timing out | `increase(rada_worker_items_total{process="worker",loop="route_learning",outcome="timeout"}[7d]) >= 2`: tenant passes went over `RADA_WORKER_ROUTE_LEARNING_BUDGET_SECONDS` 2 or more times in a week (two tenants on one night count as two); each keeps its last published routes | 0 min | Notify | `docs/runbooks/worker-backlog.md` G |

Thresholds marked `<...>` are set when the number exists (SMS budget, 7-day median); until then the rule is
created paused so it cannot fire on a placeholder.

Rules 36 and 37 count with `increase()`, which sees an event only on a series that already exists, so the
worker creates each labelled series at zero when the loop or job starts. Rules 38 and 39 read
`rada_job_interval_seconds{job}`, the schedule as the worker runs it, so no threshold is copied here. Rule 40
reads the gauge the worker sets from `core.events_backlog()`. All three landed on 2026-10-23
(`requests-to-worker.md`). `last_success` lives in process memory, so after a restart a daily job has no series
until its next run; rules 35 and 37 cover that window.

Rules 42 to 44 count the sender's outcomes with `increase()` as well, and every outcome series starts at zero
with the sender (`compose.SENDER_OUTCOMES`, 2026-10-23). `failed`, `retry` and `parked` have no rule: a budget
park is expected at the cap, and alert 34 reads the budget itself. `fault_release` (2026-10-26) has no rule
either. It counts a stopping sender that could not hand an unbegun row back. It happens only at shutdown, and the
sweep requeues the row once its lease lapses (120 s), so there is nothing for anyone to do. Rule 44's regex is
anchored, so it does not match `fault_release` or `fault_mark_lost`.

Rule 45 counts the engine loop's `failed` outcome, which also starts at zero (`runner.OUTCOMES`, 2026-10-26). A
transient failure (a deadlock, a statement timeout) counts once and clears. A refused batch repeats at every
attempt: every pass (10 s) on a small fleet, and once per pass over the fleet on a large one (1000 vehicles at 100
a batch is about 36 an hour), so more than 3 in an hour separates the two. An outage is not counted here: the
runner raises it, and rule 36 sees the loop fail. It notifies rather than pages, because the fix is always a
release from app or db, never an operator action at night, and the fares settle once the batch applies.

Rules 46 to 50 read the gauge the worker sets from `billing.job_invariants` (billing spec 6.4,
`docs/ops/metrics.md`). Each check carries its own age (5 minutes, 30 minutes, an hour, a day, 48 hours), so no
rule waits again. Every check routes to exactly one rule or is on the dashboard only
(`tests/ops/test_billing_alert_routes.py`).
- **What pages.**
  - Broken figures, as rule 10 does for fares.
  - A paybill change (rule 49), the one lever that can send every owner's money elsewhere at once.
  - A stalled statement pull (rule 50). While verification is on, every M-Pesa receipt waits for the pull, so one
    stall keeps every paying owner paused at once. The usual fix is on Rada's side: the worker's Pull loop, or its
    Daraja credentials.
- **What notifies.** Nothing else loses money overnight.
  - Each tenant's period starts on its own day (the user, 2026-10-26), so a period not issued by 06:00 is
    usually one tenant set aside. A few hours late costs that owner only those hours of their time to pay (the
    due date counts from the period's start), and the fix needs daytime staff anyway.
  - The worst case is a paid owner still paused (`collection_unreceipted_5m`, `receipt_unverified_1h`), and its fix
    needs daytime staff.
- **Dashboard only.** `price_below_terms_7d`, `invoice_extended_7d`, `paybill_advertised_7d`, `terms_lowered_7d`,
  `features_added_7d` and `receipt_off_over_ceiling_7d` route to no rule. A 7-day count stays flat when a new
  change lands as an old one leaves its window, so each one's `_1h` twin alerts instead (rule 49 for the paybill,
  rule 47 for the other five), and the `_7d` rows show the week on the dashboard. `solo_over_bound_7d` is a bound,
  not a lever, and notifies.
- **New checks.** Rule 47 matches by exclusion, so a check added later is alerted on without a row change. A new
  dashboard-only name joins rule 47's exclusion and the line above in the same change.
- **Staleness.** Rule 38 includes `billing.job_invariants`, so a stale gauge cannot silence rules 46, 49 and 50, and
  `billing.job_apply_receipts`, since an owner who paid stays paused until it runs. Issuing and reminders stay
  with rule 39, because their failures show up in the checks.
- **Until billing lands.** Rules 46 to 49 are created paused until billing's migration and worker's job row land;
  before then the gauge does not exist.
- **Until the Pull loop runs.** Rule 50 is created paused until worker's Pull loop runs in production.
  `verify_mpesa` defaults to on (0034), so with a paybill listed and no loop pulling, the check fails 30 minutes
  after 0036 lands. Until the loop runs, verification stays off in production (`billing.verify_mpesa_set`), or
  every M-Pesa receipt waits unverified. Switching it on starts the check's 30 minutes again.

## Rules deliberately absent

- Latency or saturation alerts on the API before any client exists.
- CPU alerts: the droplet is shared and CPU spikes are expected; disk and memory are the real limits.
- Any alert on a metric that has no owner who can act within the grace period.
- A billing notice share. Billing notices draw on the platform's notice share and wait at the cap, which is
  expected (rules 42 to 44). Issues are spread over the tenants' own period starts, so there is no monthly burst.
  Revisit if a day's billing notices reach half the day's notice messages (billing spec 6.5).

## Error budget

The only SLO that matters at MVP: **ingest availability**, measured as the share of 10-minute windows in
operating hours with at least one accepted record per online tracker. Target 99.0 % over 30 days, which is
about 7 hours of lost ingest a month. Rules 1, 2, 3 and 6 are its burn alerts. When the budget is exhausted,
the error budget policy is: no feature deploys until the cause is fixed and the canary has been green for
24 hours. The budget is reviewed when the first pilot tenant is live; before that there is no history to
compute it from.

## Changing an alert

1. Edit the row here (threshold, severity, runbook) in the same change as the dashboard or rule.
2. If it pages, it must name two recipients and a runbook that exists.
3. Record silenced or paused rules with the reason and the date they should be revisited.
