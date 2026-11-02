# SMS failing, budget exhausted, or a volume spike

Alerts 13, 14, 15, 29, 34 and 42 to 44. Two different emergencies share this page: owners cannot be reached (and cannot sign
in, because OTP is SMS), and we are about to spend a month's revenue on a storm (plan 9.2 failure 3).

## Symptoms

- `rada_sms_total{result="failed"}` climbing, or every send failing.
- `rada_sms_cost_cents_total` past 80 % of the monthly budget (alert 14).
- Volume more than ten times the seven-day median for the hour (alert 15): the breaker pauses sending and pages.
- Owners report no OTP code; nobody can sign in.

## First checks

```
ssh root@100.119.171.20
curl -s 127.0.0.1:9103/metrics | grep -E 'rada_sms_total|rada_sms_cost_cents_total'
journalctl -u rada-worker -n 100 --no-pager -o cat | jq -c 'select(.msg|test("sms|gateway"))' | tail -20
/opt/rada/current/.venv/bin/radactl adapters check
```

| Observation | Case |
|---|---|
| gateway returns an auth or balance error | A, credit or credentials |
| gateway unreachable or timing out | B, provider or egress |
| sends succeed but volume is abnormal | C, storm |
| sends succeed, owners still get nothing | D, delivery |
| `sms-budget` check failing: OTP at half the day | E, OTP share |

## A. Credit or credentials

The most likely cause, and the one pre-mortem 1 was written about: prepaid credit ran out and only the
developer could top up.

1. Top up from the gateway dashboard. The second person holds that login and a payment method
   (`docs/ops/dependencies.md`); they do not need the developer.
2. If it is a credential error instead, the key was rotated or revoked: put the new key in `/etc/rada/env`
   (`RADA_AT_API_KEY`), `systemctl restart rada-worker`, and re-seal the break-glass kit.
3. Drain carefully: the outbox has every queued notification. Let it drain with the per-tenant cap in force so
   owners do not receive a day of stale alerts at once. If the cap is not yet implemented, drain in batches and
   say so on the board.

## B. Provider unreachable

```
getent ahostsv4 api.africastalking.com
nft list set inet rada egress_core | head -20      # full profile only
curl -sS -o /dev/null -w '%{http_code}\n' https://api.africastalking.com/version
```
If DNS resolves but the connection is refused by our own firewall, the host is missing from
`deploy/dnsmasq-rada.conf.tmpl`: add it and re-run the bootstrap (ADR-0023). If the provider itself is down,
the outbox holds everything; OTP sign-in is broken until it returns, so tell the user.

Adapters classify a failure as `Temporary`, `Permanent` or `Indeterminate` (ADR-0015). An `Indeterminate`
result must never be resent blindly: the message may have gone out and been charged.

## C. Storm (the expensive one)

Act in this order:

1. **Stop the bleeding.** The breaker should already have paused sending. If it has not, stop the worker:
   `systemctl stop rada-worker`. A stopped worker sends nothing and loses nothing.
2. **Find the cause** before resuming: count queued notifications by dedupe key and by tenant. A rule bug
   produces many notifications sharing a cause; a real event produces few.
3. **Do not resume** until the queue has been pruned of the wrongly generated notifications (a dedupe-key
   delete through a procedure, recorded on the board) and the rule is fixed. Resuming with the queue intact
   sends the storm you just stopped.
4. Tell the user what it cost.

## D. Sends succeed, owners get nothing

Delivery reports arrive at the webhook and update the notification state. Check a specific message's state and
the gateway's own delivery report. Common causes: the number is on a different network with a delivery delay,
the sender id is not registered for that network, or the number is wrong. Nothing to fix on our side beyond
confirming the state is recorded.

## E. OTP has taken half the day (alert 34)

The day's SMS budget (cents and messages, reset at 03:00 Nairobi) is shared by OTP and owner notices. Notices may
use at most their share (seeded 70 %), so OTP always keeps some. OTP has its own ceiling (refusal `otp_share`,
seeded at 80 % of cents and messages), so a flood of sign-in codes cannot silence no-payment and tamper notices.
Inside the notice share, the security reserve (seeded 5 % of the day, 1 to 20 and below the share) is kept for the
warning to an old number and the security alert: other notices stop at the share less the reserve (refusal
`notice_share`), and only the worker's security texts may use the rest. Per-number limits (3 an hour) do not bound
the total: a flood spread over every registered number sends 3 an hour to each. The page fires at half of either
limit so a person looks while half the day is left.

```
set -a; . /etc/rada/env; set +a
/opt/rada/current/.venv/bin/radactl ops sms-budget            # the share, as rada_worker; exit 2 while paging
psql "$RADA_DB_WORKER_DSN" -c "select kind, outcome, ip, count(*) from identity.login_events_since(now() - interval '1 hour', 1000) group by 1, 2, 3 order by 4 desc limit 15"
```
- Many sends from few addresses: the per-IP class should be refusing them; if it is not, that is a security
  finding (raise it the same day). Few sends from very many addresses to many numbers: a distributed flood.
- Genuine demand (a SACCO onboarding its drivers in one morning): staff raise the day's budget with
  `alerts.sms_budget_set` and record why. Never raise it to outlast a flood: that only buys the attacker more.
- A flood: tell the user. Signed-in owners keep their sessions, so the cost of letting OTP run out is new
  sign-ins only; the cost of notices running out is the product. The user's decision (S4,
  `docs/security/threat-model.md` section 8) is the 80 % OTP ceiling, so notices keep a floor.
- The summary ends with the security reserve in cents and messages at today's limits. "holds no message at
  today's limits" means the integer floors left it empty at a small cap, so an owner-alert storm can hold a
  security warning until 03:00. It never pages: raise the cap or the reserve with `alerts.sms_budget_set_v2`
  (`docs/runbooks/db-alerts.md`, Changing the limits) and record why.
- A page that stays on after the burst has ended: open reservations count as used, and one left by a crashed
  API process stays open until the stale-reservation job releases it (`alerts.job_release_stale_sms_reservations`,
  which no process runs until `rada-worker` is in `RADA_UNITS`) or the day resets at 03:00. Compare
  `psql "$RADA_DB_WORKER_DSN" -c "select otp_reserved_count, otp_messages from alerts.sms_budget_status()"`:
  reservations that do not fall over ten minutes are stale, not spend.
- The check itself failing (`sms budget unreadable` in the ping body) is a database or grant problem, not
  spend: `radactl ops readyz` and `docs/runbooks/database-full.md`. The ping names only the error's type and
  code; the error itself is in `journalctl -u rada-sms-budget`.

## F. The sender: unknown sends, a lost claim, database faults (alerts 42 to 44)

```
curl -s 127.0.0.1:9103/metrics | grep 'rada_worker_items_total{loop="sender"'
journalctl -u rada-worker --since -1h --no-pager -o cat | jq -c 'select(.event == "alerts.notice_fault" or .event == "worker.loop.failed")'
```
- **Unknown (42).** The provider timed out or answered 5xx after the request left (`Indeterminate`, section B),
  or the send passed the sender's deadline (`RADA_WORKER_SENDER_DEADLINE_SECONDS`, 70 s). The message may have
  gone out and been charged, so it is never resent, and the delivery report settles it later. A run of them is
  the provider slow or down: section B. Never resend one by hand.
- **A lost claim (43).** A claim's lease ran out while its send was in flight. Keep
  `RADA_WORKER_SENDER_LEASE_SECONDS` (120 s) well above the deadline; when sends are slow, raise the lease, not
  the deadline, and restart. Start-up refuses a batch the lease cannot cover, so a bad pair cannot start.
- **Database faults (44).** `alerts.notice_fault` names the step (`begin_send` or the mark) and the error code.
  The sweep settles a row left claimed: before `begin_send` it is sent again, after it it is `unknown` and never
  resent (ADR-0034 section 5). Look at the database: `radactl ops readyz`, `docs/runbooks/database-full.md`,
  and `docs/runbooks/worker-backlog.md` section D for a long writer.

## Verification

```
curl -s 127.0.0.1:9103/metrics | grep -E 'rada_sms_total|rada_sms_cost_cents_total'
psql "$RADA_DB_WORKER_DSN" -c "select * from core.events_backlog()"
```
Failures stop, the outbox drains at a sane rate, a test OTP to the developer's own number arrives, cost per
hour back to normal.

## Follow-up

- Every storm gets a regression test for the rule that caused it.
- If the budget was the binding constraint, set the monthly figure in `docs/ops/alerts.md` rule 14 so the
  threshold is real rather than a placeholder.
- Re-check the balance alert actually fires at 20 % remaining: that is the control that should have caught A.
