# ADR-0030: Three rules for money

## Status

Accepted, 2026-10-17. Covers the `payments` module (migration 0017).

## Context

The product's claim is that an owner can see what their vehicle took today. Everything else in the system is in
service of that number, so the number has to be defensible: an owner who disputes it must be able to be shown
where every shilling came from, and a number that moves on its own destroys the claim faster than a number that
is missing.

The input is an HTTP request from Safaricom that arrives once, twice or not at all, minutes or days after the
trip it pays for, sometimes with an account reference typed by a passenger, sometimes for a till that was
reassigned last week, and occasionally reversed afterwards.

## Decision

Three rules, in order of precedence. Where they conflict, the earlier one wins.

1. **Nothing is judged at the door.** `payments.inbox_append` takes the raw request body as bytes before any
   parsing and refuses only what would make the row unusable: the source, the size, the header shape. A
   malformed body, a duplicate confirmation and an outright attack all become rows. The body, its source and
   its arrival time are then immutable (a trigger, `RD403 inbox_immutable`), because they are evidence; the
   verdict columns beside them are annotations. An unparseable body is also the input to the next version of
   the parser, which is a second reason never to drop it.
2. **Deduplication is on `payments.payments.trans_id`, never in the inbox.** The column is unique system-wide
   and `job_process_inbox` inserts with `on conflict do nothing`. Two confirmations of one TransID are both
   recorded as inbox rows, because the second is evidence of a retry and sometimes of a replay, and exactly one
   of them becomes a payment. Safaricom retries, and a double-counted fare is money the owner did not take.
   This is the rule that must never be relaxed for convenience.
3. **A payment resolves against the world as it was at the payment's own time.** The vehicle comes from
   `fleet.vehicle_by_payment_target(shortcode, account_ref, trans_time)`, which reads the effective-dated
   target in force then, not the one in force now. A till reassigned this morning does not re-attribute
   yesterday's money. The trip is the one whose window contains `trans_time`, or else the next trip starting
   within 30 minutes from a zone, which is a fare paid at the stage before departure.

Four consequences of those rules are worth stating as decisions in their own right.

4. **Money that cannot be placed is stored, not dropped.** No vehicle means `unmatched` with no tenant, visible
   to staff through `payments.unmatched_list`. A non-positive amount, or a `trans_time` more than seven days
   from arrival, is `rejected` with a reason. A payment nobody can find is the worst outcome in the system.
5. **Manual attachment is a different state.** `payments.assign_unmatched` sets `assigned`, never `matched`, so
   every report can separate measured money from stated money. It is refused when the vehicle was not on that
   trip at the payment's time, allowing 30 minutes either side (`RD409 payment_time_outside_trip`), because the
   value of the number is that it is not guessed. The reason is required, audited, and kept in
   `payments.assignments` with who did it, so the trail survives a later reversal.
6. **A reversal subtracts and announces.** The payment is never deleted; it becomes `reversed`, its amount
   leaves the trip, and `payments.reversed` goes on the outbox so the owner can be told rather than discover a
   number that changed by itself.
7. **The day has invariants and they report rather than raise.** `payments.job_invariants` returns four rows
   with the numbers behind each: every inbox row of the day reached a terminal state; the count of **distinct**
   TransIDs among accepted rows equals the payment count (distinct, because a retry is not a missing payment);
   the payment count equals the sum of the per-state counts; and every trip's `taken_cents` equals the sum of
   its matched and assigned payments. A canary that cannot report is worse than a failing invariant, so ops
   decides what to page on.

Money is integer cents everywhere, with a ceiling on every amount (10000000 cents, a hundred thousand
shillings), because an unbounded amount is a bug waiting to be a loss.

## Alternatives considered

- **Dedupe in the inbox, on a unique `trans_id`.** Rejected: the second confirmation would be refused at the
  door and we would lose the evidence that a retry happened, which is exactly what you need when a figure is
  disputed. Adapters asked for this explicitly and the reasoning agrees.
- **Reject unparseable bodies with a 400 to Safaricom.** Rejected: Safaricom would retry, we would still have
  nothing stored, and the parser bug would be invisible.
- **Resolve the vehicle against the current payment target.** Rejected: it silently rewrites history every time
  a till moves, which is the single most dangerous thing this module could do.
- **One `payments` table with a nullable trip and no state column.** Rejected: `matched`, `assigned` and
  `rejected` must be distinguishable in a report, and a null trip cannot say why.
- **Deleting a reversed payment.** Rejected: the inbox body would still exist, so the only effect would be to
  make the two disagree.
- **Raising on a failing invariant.** Rejected, see decision 7.
- **Floating point for amounts.** Never considered seriously, listed because it is the classic way to lose this
  argument quietly.

## Consequences

- `payments.inbox` and `payments.status_results` carry no tenant column and no RLS: a row arrives before anyone
  knows whose money it is, and an unmatched payment belongs to nobody. They are reachable only through
  procedures that assert a staff permission or run as the worker, and no process role holds a table privilege.
- `job_process_inbox` takes rows `for update skip locked`, so several worker passes can run without fighting,
  and it locks the trip row before adding to `taken_cents`.
- `taken_cents` on a trip is a running total maintained by three procedures (process, assign, reverse). The
  fourth invariant exists precisely because a running total can drift, and it is the one most likely to catch a
  future bug.
- Until the trip engine runs for a vehicle, its payments wait as `pending` and become `unmatched` after a day,
  which is correct rather than broken (see the amendment below).
- The hesabu screen counts zero expected for a trip whose route has no published median, so a new route lowers
  the expectation rather than inventing one. That is deliberate and should be visible in the UI as "no
  expectation yet" rather than as a zero.

## Fool pass

- "Safaricom sends the same confirmation three times and the owner's day triples." Checked, and this is rule 2:
  the unique `trans_id` with `on conflict do nothing` makes the second and third duplicates, counted and
  reported, with the inbox rows kept. The test asserts the trip total does not move.
- "An owner changes their till at noon and the morning's payments jump to another vehicle." Changed before it
  could happen, and this is rule 3. The test sets a new till and then processes a payment timestamped before the
  change, asserting it still resolves to the original vehicle.
- "A passenger types the account reference in lower case with spaces and the payment is lost." Checked: the
  paybill match trims and compares case-insensitively, with a test.
- "Someone attaches yesterday's payment to today's trip to make the numbers add up." Changed: the time window
  is enforced in SQL with 30 minutes of tolerance, the state becomes `assigned` rather than `matched`, and the
  reason and the actor are recorded.
- "A webhook with a bad signature is dropped and nobody notices someone probing it." Changed:
  `inbox_mark_mismatch` keeps the body, records why, and raises `security.alert` with the peer.
- "A reversal quietly lowers yesterday's number and the owner thinks we lost their money." Changed: the
  reversal appends an event so the owner is told, and the payment row stays with its reason.
- "Two workers process the same inbox row and the fare lands twice." Checked: `for update skip locked` on the
  inbox and `for update` on the trip, plus the unique `trans_id` as the final arbiter.
- "`taken_cents` drifts from the payments behind it after a bug." Accepted and detected rather than prevented:
  the `trip_totals` invariant compares them for every trip of the day.
- "An inbox row sits in `parsed` for ever because the adapter crashed between marking and processing." Detected:
  the `inbox_accounted` invariant fails for that day, which is what it is for.

## Amendment 2026-10-23: a payment's trip is decided once the trips around it are final

The app's review found that rule 4 as first built matched each payment seconds after it arrived. A matatu takes
fares while it dwells at the stage, but the engine writes a trip only once the departure is confirmed, about a
kilometre out, and the worker writes it a batch later. A stage fare therefore found no trip and was stored
`unmatched` for good, since nothing re-matched it. A fare taken in the closing dwell found the previous trip still
`live`, so it matched the wrong run. Both errors hit exactly the fares the product exists to count, and they
feed the expected-takings medians and the payment alerts.

Decision: a payment whose vehicle is known is stored `pending`, the vehicle's money with its trip undecided.
`job_process_inbox` places it, by the same two rules, only once the vehicle's engine cursor is `p_settle` (45
minutes by default, 30 minutes to 6 hours) past `trans_time`. That covers the 30-minute stage window plus the
engine's confirmation lag. A payment still pending a day later becomes `unmatched` ("no trip data for that time"),
so a dead tracker cannot hold money out of the hand-assignment list for ever. `hesabu` counts pending money,
because the vehicle is certain and only the trip waits. The paid-run rule (`arrived`, `short_turn`) is now one
function, `trips.is_paid_run`, used by expected takings, `hesabu` and the payment alerts.

Rejected: matching inside `trips.engine_apply`. It would have the trips module write payments, and every engine
batch would pay for a payments scan. Also rejected: re-matching `unmatched` payments later. A payment's state
must change for a reason a person can read, not flicker. Also rejected: an explicit "final until" watermark from
the engine. It would be more exact, but it is a new engine output; the cursor already exists, and `p_settle` makes
the margin tunable without a migration.

Fool pass:
- "A fare paid at the stage before departure is lost." Fixed, and asserted: the fare waits as `pending` while the
  engine is behind it and lands on the trip it paid for once the engine passes.
- "A fare taken in the closing dwell is credited to the run that just ended." Fixed, and asserted: the previous
  trip is live when the fare arrives, the fare waits, and it lands on the next run.
- "The engine is down for a day and every fare goes to hand assignment." Accepted. That is an outage, and the
  payments are not lost: they are listed with the reason, and the owner's day still counts them as the vehicle's
  money until they become `unmatched`.
- "A reversal or a hand assignment races the matcher." Checked: the matcher takes the payment `for update skip
  locked` and re-reads its state under the lock; `assign_unmatched` accepts only `unmatched`, and `mark_reversed`
  accepts `pending`.

## Amendment 2026-10-23: what the reckoning counts (db review DB-01, DB-07)

`hesabu` counted pending money but dropped it when it aged into `unmatched`, so a dead tracker took a day's fares
off the owner's number for good (measured: 5000 to 0, with no event). And a trip that crossed 03:00 showed its fare
on the next day (-X on one day, +X on the other, with every invariant passing). Decision: M-Pesa on the reckoning is
every payment whose vehicle is known except rejected and reversed ones, because money that reached the vehicle's
till is the vehicle's whether or not a trip was found for it; matched and assigned money counts on its trip's
operating day, pending and unmatched money on its own. Unmatched money still waits in `unmatched_list` for a hand
assignment. Rejected: a separate `unplaced_cents` column, which changes the screen's type for a number the owner
reads as "my money" anyway; and a `payments.unplaced` event, which has no consumer yet (the unmatched list is the
place to act on it).
