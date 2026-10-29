# ADR-0033: Alerts are incidents, notifications are an outbox, and the database decides who may be told

## Status

Accepted, 2026-10-23. Covers `alerts.*` apart from the SMS budget (migrations 0020 and 0022,
`db/procs/alerts/015` to `370`). The contract is `db/CONTRACT.md` "Alerts", which adapters and app reviewed before
any SQL was written.

## Context

An owner wants to hear when a vehicle ran a paid trip and no M-Pesa came in, when a tracker was installed, and when
a payment was reversed. They do not want to hear it twice, at 02:00, or about a vehicle they do not manage. The
platform does not want an alert storm to spend the SMS money that OTP logins need. The worker sends the messages,
and it can die mid-send or run twice at once.

## Decision

1. **An alert is one incident.** `(tenant_id, dedupe_key)` is unique. Raising a known key adds an occurrence and
   changes nothing else, even on a resolved alert: the key names the incident, so a new incident needs a new key.
   The rule job builds keys from the trip (`no_payment:<trip>`), so a second run cannot raise the same alert again.
2. **Notifications are an outbox, not a send.** `raise_alert` stores the alert, appends `alerts.raised` and queues
   the notifications in one transaction. The worker sends after commit (engineering non-negotiable 2). A
   notification never stores a phone number. The claim reads the recipient's current phone and returns it, so a
   phone change between queueing and sending goes to the new number, and nothing in the table is worth stealing.
3. **The database chooses the recipients.** `notify_members` is the one fan-out. A recipient is an active member
   whose user is active, whose role holds the named tenant permission, and whose vehicle scope covers the vehicle.
   A fleet-wide notice reaches unscoped members only. The worker cannot get this wrong, because it never chooses.
4. **The claim judges each row under its lock, in a fixed order.** A recipient who has left the tenant fails the
   row. No phone parks it for an hour. A row that has never held a slot of the tenant's daily cap takes one, or
   parks until the next operating day. `cap_day` records the slot, so a retried row never takes a second one. The
   order matters: a row that would fail or park takes no slot.
5. **`begin_send` is the fence.** A lapsed claim without it provably sent nothing and is requeued. A lapsed claim
   with it may have reached the provider, so it becomes `unknown` and is never resent. A lease that runs out before
   `begin_send` is no longer held, so a slow worker cannot begin a send the sweep is about to requeue. The decision
   is made under the row lock, so it does not depend on the worker's clock or speed.
6. **Marks are safe to retry.** The same worker repeating the outcome it last recorded gets the current status back.
   The worker whose claim the sweep turned `unknown` may still record the true outcome.
7. **Quiet hours are a filter, not a park.** Between 21:00 and 06:30 Nairobi (the user's window, confirmed 2026-10-26) only
   critical rows are claimable. `alerts.in_quiet_hours(p_at)` is the one reader of the window, and the time is
   passed in so tests do not depend on the hour they run.
8. **The rule job judges a trip only when the money has had its chance.** It does not judge while:
   - an inbox row from before the trip's cut-off is unprocessed;
   - no inbox row has arrived since the cut-off, so there is no proof the callback path was alive;
   - the vehicle has a pending payment from before the trip ended.
   A trip still waiting when it leaves the lookback is never judged. After a long outage the alert would be news to
   nobody, and `waiting` is the number ops watch. Only the first alert of a kind for a vehicle in an operating day
   notifies anyone.
9. **No phone number in free text.** Title, body and params are refused when `alerts.phone_shaped` matches. That
   is E.164 with a plus, or a Kenyan mobile in local or international form, standing alone. A uuid group, an IMEI
   and a masked payer do not match.

## Consequences

- The worker's protocol is short: claim, `begin_send`, send, mark, and treat `RD409 notification_state` as "skip".
  It holds no timers. The rules are SQL jobs it calls on a schedule, idempotent through the dedupe key.
- At-least-once is narrowed to "at most once after `begin_send`". A crash between `begin_send` and the provider's
  answer loses that message, shown as `unknown`, rather than sending it twice. For an SMS that costs money and
  annoys, that is the right side to fail on.
- A tenant cap of zero silences SMS for that tenant. Rows park, then expire, and the history shows why.
- The rule job reads every tenant's recently ended trips every few minutes. Migration 0022 indexes `ended_at` so the
  read grows with the window, not with the history.
- `p_limit` on the claim counts rows looked at, so a batch can return fewer rows than asked while more wait. The
  next call takes them.

## Rejected

- **Store the phone on the notification.** The destination would be stale after a phone change, and the table
  would be a list of numbers.
- **Let the worker choose recipients and pass user ids.** Every caller would have to re-implement the scope rule,
  and a mistake would tell a conductor about another plate.
- **Read the SMS ledger to decide whether a lapsed claim sent.** adapters proposed this in review. A worker that
  outlives its lease could still send after the ledger was read. The row lock is the only fence that holds whatever
  the worker's speed.
- **Park rows during quiet hours.** It would need a wake job at 06:30 and would reorder the queue. A filter at claim
  time does neither.

## Fool pass

- "A worker claims, the network drops, and it marks again." The repeat returns the current status. A different
  outcome after the fact is refused.
- "The sweep and a slow mark race." Both take the row lock. Either the mark lands first and the sweep finds
  nothing, or the sweep makes the row `unknown` and the late mark is still accepted from that worker.
- "A raise during an incident never reaches the parked rows." `sms_budget_set` wakes rows parked on the budget, and
  `tenant_cap_set` wakes rows parked on the tenant cap when the effective cap rises. A cut wakes nothing.
- "The no-payment rule fires during an M-Pesa callback outage and tells every owner their drivers stole." It waits
  for proof that the callback path was alive after the trip's cut-off, and for the matcher to finish.
- "A conductor scoped to one plate lists fleet-wide alerts, or probes alert ids." Fleet-wide alerts are for unscoped
  members only. Every miss is `alert_not_found`, whether the alert is unknown, another tenant's or outside the
  scope.
- "A uuid in the params is read as a phone number and the alert never sends." A digit run inside a hyphenated uuid
  group does not match. `db/tests/alerts/raise_and_notify.sql` has the vectors.
- "Two rule runs at once raise everything twice." They serialise on a transaction advisory lock, and the dedupe key
  would stop the second anyway.
- Not tested in pgTAP: two workers claiming at once (skip locked needs two sessions), and a rule run that finds the
  lock held. Both rest on PostgreSQL primitives, not our logic. The app's worker tests are the place for the first.

## Amendment 2026-10-23: the fence keys on the claim, and the claim re-checks the recipient

The db review found two holes in this design.

1. **The fence trusted the worker name (DB-04).** It keyed on `claimed_by`, and a repeat `begin_send` was allowed
   by design. A slow sender's lease could lapse, the sweep requeue the row, and a worker of the same name claim it
   again. Both senders then passed `begin_send`, and the SMS went twice. Now every claim issues a `claim_token` from
   a sequence, and `begin_send` and `mark` take that token in place of the name. The token names one claim and is
   never reused, so an old sender is refused whatever it is called. A uuid was rejected because the token needs to
   be unique, not unguessable: only `rada_worker` can call these procedures.
2. **The claim re-checked only membership (DB-06).** A member who lost a plate from their scope, or a role that lost
   `alerts_manage`, still got notices already queued, for up to 72 hours. Rows from `notify_members` now keep the
   permission and vehicle they were sent for, and the claim applies the same predicate, `alerts.recipient_entitled`.
   A row that fails it is `failed` with `recipient_out_of_scope`. Rows queued for one named user by
   `notification_enqueue` carry neither, and are still checked for membership only.

Also from the review (DB-05): claims spanning the same tenants in different orders could deadlock on the day
counters. The claim now takes its rows first, then locks those tenants' counters in tenant order before judging any
row. The token and the re-check are tested in `db/tests/alerts/notifications.sql`. The lock order needs two
sessions to show, so it is argued here, not tested.

## Amendment 2026-10-23: a key names an episode, and each SMS class is held to its own use

1. **`payment_target_missing` keyed the vehicle, not the lapse (DB-08).** Decision 1 was right: a key names one
   incident. The rule broke it by naming an object whose condition can end and come back. A till that was set and
   then lapsed again after the owner resolved the first alert raised nothing. The key is now
   `payment_target_missing:<vehicle>:<target that ended last before the trip, or never>`. A resolve during the same
   lapse holds, and the next lapse is a new alert. The review also offered "reopen a resolved alert on any new
   occurrence". That was rejected: the condition persists while the till is missing, so every run would reopen what
   the owner had just dismissed, and notify again. Only the rule knows where an episode ends, so the rule names it.
2. **The notice share could be 100 % (adapters F11).** `sms_budget_set` takes 10..90, and migration 0025 holds the
   stored rows to it, so an alert storm always leaves OTP a tenth of the budget and the message cap.

3. **The worker chose its own class (DB-19).** `rada_worker` now holds only `sms_budget_reserve_notice`, whose
   class is fixed, so a worker bug cannot spend OTP's share. `rada_api` holds both entries.
4. **The notice share counted OTP's spend (DB-15, part 1).** An OTP burst past 70 % stopped every notice, although
   notices had sent nothing. `sms_days` now counts OTP's own use (migration 0026), and the share compares notice
   use: the total minus OTP, in cents and in messages. Spend settled with no reservation has no class. It counts
   against notices, so it never eats OTP's share.

Adapters agreed to 3 and 4 before any SQL was written, because the CostMeter contract and its shared suite are
theirs.

5. **OTP could spend the whole day (DB-15, part 2).** Identity limits OTP per phone (3 an hour) and per IP (20 an
   hour), Kenyan numbers only. A flood spread over R registered numbers still sends 3R an hour, and the seeded 500
   messages go in minutes, which silences tamper and no-payment notices until 03:00: exactly what a colluding crew
   wants. That morning the user chose no ceiling. The same day, asked again by security with that choice in front
   of them, the user turned one on at 80 % of the day's cents and of its messages. `sms_budget_reserve(..., 'otp')`
   now refuses with `otp_share` when OTP's own use plus the estimate would pass `otp_share_pct` of either, checked
   after `budget` and `message_cap`. `sms_budget_set` takes the share, 50..90, so notices always keep a tenth, as
   the notice share already left OTP a tenth. Identity raises `security.alert` `sms_budget_exhausted` on the
   refusal; ops pages at 50 %. It landed in two steps. Migration 0028 seeded 100, which adds no limit, because the
   shared meter contract had cases that send OTP alone, and with both shares under 100 one class can no longer
   reach the budget by itself. Migration 0029 seeded 80 once adapters' cases, app's wrapper and ops' tests passed
   the share, and `sms_budget_status` reports it.
   Rejected: a per-prefix OTP limit, which security declined.

## Amendment 2026-10-26: a claim may hand back a row it has not begun

The worker's ask. At shutdown the sender holds rows it claimed but has not begun. It parked them with
`worker_stopping`, which reads as a refusal in the tenant's history, or it could leave them for the sweep, which
waits out the lease. `alerts.notification_release(p_id, p_claim)` ends the claim at once. The fence decides it as
it decides the sweep: before `begin_send` nothing was sent, so the row is `queued` again with its own `not_before`,
no attempt and the tenant-cap slot it took; after `begin_send` the claim must be marked, and release refuses with
`RD409 notification_state`. The protocol stays claim, `begin_send`, send, mark, with release as the way out
before `begin_send`.
