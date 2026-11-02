# Runbook: alerts, notifications and the SMS limits

Schema `alerts` (ADR-0033 for alerts and notifications; the SMS budget is in `apps/api/db/CONTRACT.md`). The worker
sends notifications; the database decides who receives them, when, and how many.

## Normal operation

The worker calls these on a timer, as `rada_worker`:

| Job | Every | What it does |
|---|---|---|
| `select * from alerts.job_notifications_sweep()` | minute | requeues lapsed claims, gives up (`unknown`) on ones that began sending, expires stale rows |
| `select * from alerts.job_trip_payment_alerts()` | 5 minutes | raises `no_payment`, `low_payment` and `payment_target_missing` on paid runs |
| `select alerts.job_release_stale_sms_reservations()` | 5 minutes | settles SMS reservations whose process died mid-send |
| `select * from alerts.job_prune()` | daily | deletes finished notifications and settled reservations older than 90 days |

Watch:
- `waiting` from `job_trip_payment_alerts`. It grows when the M-Pesa callback path is down or the matcher is behind.
- The share of notifications that are `parked`, `unknown` or `expired` (query below).
- `alerts.sms_budget_status()`: `refused` above zero means OTP or notices were turned away today. Page when
  `otp_spent_cents + otp_reserved_cents` reaches half of `budget_cents`: that is an OTP flood getting past
  identity's limits, and it spends what logins and notices share. Notice use is each total minus its `otp_*` part.
  `security_reserve_cents` and `security_reserve_messages` are the security reserve at today's limits; 0 in either
  means it holds no message (`radactl ops sms-budget` says so, `docs/runbooks/sms-outage.md` section E).

## Changing the limits

The setters are `rada_api` procedures that check a staff actor. Until the staff screens exist, an operator calls
them from psql on the droplet as the owner, passing their own staff user id as the actor. Every call is audited
under that id.

```sql
set role rada_api;
-- platform SMS budget: cents a day, messages a day, default per-tenant SMS a day, notice share % (10..90, the rest
-- is kept for OTP), OTP's own ceiling % (50..90), and the security reserve % (1..20, below the notice share; only
-- the worker's security texts may use it)
select alerts.sms_budget_set_v2('<staff uuid with platform_settings>', 50000, 500, 50, 70, 80, 5);
-- quiet hours, Nairobi time; equal times switch them off
select alerts.quiet_hours_set('<staff uuid with customer_billing_edit>', '21:00', '06:30');
-- one tenant's daily SMS cap: 0 silences it, null returns it to the default
select alerts.tenant_cap_set('<staff uuid with customers_edit>', '<tenant uuid>', 200);
reset role;
```

`sms_budget_set_v2` applies to today at once and wakes rows parked on the budget; the five-limit `sms_budget_set`
does the same and keeps the current reserve. `tenant_cap_set` wakes that tenant's
rows parked on the cap when the effective cap rises. A cut takes nothing back.

## Symptom: an owner says they were never told

1. Find what happened to their notifications, as the owner role (no process role reads tables):
   ```sql
   set role rada_owner;
   select set_config('app.bypass_rls', 'on', true);
   select status, last_error, count(*), max(created_at)
   from alerts.notifications where tenant_id = '<tenant uuid>' and created_at > now() - interval '2 days'
   group by 1, 2 order by 3 desc;
   ```
2. Read the result:
   - `parked` / `tenant_cap`: the tenant hit its daily cap. Raise it with `tenant_cap_set` if the volume is real.
   - `parked` / `sms_budget_exceeded`: the platform budget is spent. Check `alerts.sms_budget_status()` and raise
     it with `sms_budget_set`; investigate first if the spend is not explained by traffic.
   - `parked` / `no_contact`: the member has no phone. They add one; the row is retried hourly until it expires.
   - `failed` / `recipient_inactive`: the member left the tenant or was disabled before the send.
   - `unknown` / `claim_expired`: the worker died after handing the message to the provider. It is never resent.
     Many of these mean the worker is crashing mid-send (`worker-backlog.md`).
   - `expired`: nothing sent it in time. Look for quiet hours (only critical rows go out at night), a stopped
     worker, or a long park.
   - No rows at all: no alert was raised. Check `waiting` from the rule job, and whether the vehicle has a payment
     target (`payment_target_missing`). That alert is raised once per lapse, so a resolved one stays resolved
     until the till is set and lapses again; `target_missing` from the rule job counts the skipped trips meanwhile.

## Symptom: `waiting` keeps growing

The rule job will not judge a trip until money could have arrived. Either no inbox row has arrived recently (the
callback path is down: `daraja-outage.md`), an old inbox row is still unprocessed, or payments are stuck
`pending` (the engine cursor is behind: `worker-backlog.md`). Trips that leave the 12-hour lookback while waiting are
never judged, on purpose; nothing needs replaying when the path recovers.
