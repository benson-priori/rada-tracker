# ADR-0035: Billing is a ledger over a stored period chain, paid into Rada's own listed shortcodes

## Status

Accepted, 2026-10-26, for migration 0034. Amended 2026-10-27 for the spec's drafts 4 and 5
(`docs/handoffs/specs/billing.md`). Worker, adapters, app and ops-and-security reviewed each draft before any SQL
was written. Security reviewed it three times (`docs/reviews/2026-10-26-security-billing-spec.md`), and also
reviewed adapters' money-in tables.

Every question is answered by the user:
- **V: Pull Transactions** (decision 9; migration 0036).
- **Q15b: an approval engine with rules as data,** set by Rada's staff admin and never hard-coded (decision 8).
- **Q18: a fresh trial at billing's start** (decision 5).
- **Q19: periods of any length.** The rules inside a long period, L1 to L7, were taken as db recommended them
  (decisions 3 and 5).

The amendment changed decisions 1, 3, 5, 6, 8 and 11. It added the rejected options and the fool-pass items marked
"(drafts 4 and 5)".

Amended again 2026-10-27 for draft 6, which folds what the 0034 build decided. Worker's pre-mortem (PM-6, PM-7) and
security's review section 19 (SEC-41) drove it. Security closed SEC-41 (2) and (3) in its section 21; (1), app's
`change_applies_on`, waits on its check. It changed decisions 5 and 10, added
decision 12, and added the items marked "(draft 6)".

## Context

Rada charges each tenant per vehicle per period, at the price of the tenant's package. Packages are staff data:
name, price, features and a period of any number of days. Each tenant bills on its own cycle, from where its trial
ended. Owners pay into Rada's own paybill through the same Daraja C2B path that carries fares, and finance staff
also record cash and bank money, credit notes and refunds.

The worker runs the jobs. It can be late, stopped under `JOBS_OFF`, or run twice at once. A link, a price edit or
a suspension can commit in the same second a period starts. The confirmation body is believed only as far as the
origin check, and anyone who forges one also knows the TransID they made up. A wrong number on an invoice is worse
than a late one, because the owner disputes the whole product with it. Which staff actions need a second person is
the user's to set from the panel, and will change.

## Decision

1. **A ledger, never edited.** An invoice's lines are immutable, and allocations and refunds are append-only, by
   trigger. An invoice changes only in its status, its paid and credited sums, its due date and its reminder step.
   A correction is a credit note; there is no void.
   - One internal procedure, `billing.allocation_add`, writes every allocation. In the same statements it moves
     `invoices.paid_cents` and `receipts.allocated_cents`.
   - The receipt's check `allocated_cents + refunded_cents <= amount_cents` makes applying or refunding too much a
     refusal by the database. A pending refund counts, so money waiting to be refunded cannot be spent.
   - Money moves only from an active receipt to an invoice of the receipt's own tenant. `allocation_add` checks
     it, and a deferred constraint trigger and the receipt guard back it up (SEC-28).
   - `billing.job_invariants` re-derives every counter from its rows.
2. **One list of Rada's shortcodes, in `core`, checked at both doors.** `core.collection_shortcodes` is the list.
   - `fleet.vehicle_set_payment_target` refuses a listed shortcode, retired or not.
   - Adding a shortcode refuses one any vehicle target ever used.
   - So the two can never overlap, whichever was written first, and a retired Rada number never becomes a
     tenant's.
   - A payment into a listed shortcode becomes `payments.payments` state `collection`, with no tenant, vehicle or
     trip. Every fare read already filters on named states, so it never reaches a hesabu.
   - `payments.trans_id` stays unique across fares and billing, so one TransID is never paid twice.
   - The list lives in `core` because payments and fleet must not depend on billing.
3. **Periods are a stored chain, not a rhythm.** `billing.periods` holds each tenant's periods end to end:
   - a period is inserted only at `accounts.next_starts_on`, under the account lock, and moves it to its end;
   - `unique (tenant_id, starts_on)`, `unique (tenant_id, ends_on)` and a `btree_gist` exclusion on the date range
     refuse an overlap in the database itself;
   - a trigger keeps rows immutable. There are two exceptions, both only on the tail: a skip's end grows while
     the skip lasts, and a billable period's end moves earlier, once, to one of its own marks, for an upgrade.

   Each period stores its kind (`trial`, `billable` or `skipped`), and what was in force at its start: the
   package, the unit price, the due days, `period_days` (1 to 366), `mark_days` and the package's features.
   Nothing reads them again.

   **Marks (drafts 4 and 5).** A long period is billed in blocks:
   - its marks fall every `mark_days` (30, staff-set 7 to 31), while the last stretch stays at least one mark long.
     So periods under 60 days have none, and monthly tenants see no change;
   - each boundary, a period's start or a mark, is decided by the same run and has at most one invoice:
     `unique (tenant_id, boundary_on)`;
   - `accounts.block_from` holds the current block's start. A mark passed while the tenant is not active decides
     nothing, and the block runs on to the next mark that decides.
4. **The figures are fixed at the boundary, whenever the run happens.** For a boundary at instant `b`:
   - package terms, tenant prices and subscriptions are keyed by `from_at`, never earlier than `now()` when
     written;
   - links cannot be backdated;
   - the tenant's status is read from `tenancy.tenant_status_log` as at `b`.

   The run decides a boundary only from `b` plus 15 minutes, past the statement and idle timeouts, so a change
   begun before `b` has committed. Its `p_as_of` is refused when later than `now()`, so a test can run in the past
   but nothing bills early. One function each gives the day (`day_start`, `day_of`, Africa/Nairobi), the period at
   an instant (`period_at`), the terms (`period_terms`) and the lines (`lines_for`). The run, the preview and the
   tests call the same ones.
5. **Who is billed (Q1, Q2, Q16, C3, L1 to L4).**
   - Every vehicle with a link open at a period's start is billed in advance, at the period's price.
   - **Inside a long period,** a vehicle linked at a mark pays from the mark to the period's end, by the day, half
     up (L1).
   - **Arrears.** A vehicle first linked inside a block, with no link at the block's start, and not new, pays from
     the block's start. That is billed at the block's end: at the next mark, or for the last block, on the next
     period's invoice (C3).
     - "New" means no link of the same vehicle, plate or device in the 60 days before its first link in the
       block.
     - It is judged per block, so a vehicle is new for the rest of one block at most, however it is unlinked and
       relinked over the marks (SEC-23).
   - **An upgrade inside a long period** ends it at the next mark. The unused part of each line is credited, rounded
     down, by a system credit note, and a new period starts on the new package. There is at most one cut per
     period (L2). A downgrade waits for the next period and refunds nothing (L3).
   - **(draft 6) The choice is frozen, and the cut re-checks it (PM-6, PM-7, SEC-41).**
     - `subscription_change` stores what it promised, `kind` (`upgrade` or `other`) and `applies_on`, with no
       defaults, from one `billing.change_applies_on`. The panel shows the stored day.
     - A choice is an upgrade only when `billing.is_upgrade` holds. That needs a strictly higher `rank` than the
       running period's package. It also needs a daily price for the tenant at least the running period's frozen
       one: tenant prices are included through `billing.terms_for`, and the prices are cross-multiplied in bigint.
       So a rank-99 package at KSh 0 is never an upgrade.
     - A package's `rank` is fixed once it is inserted (RD403 `billing_immutable`), and display order is its own
       `sort_order`. A rank edit cannot turn a pending downgrade into a cut.
     - A choice is refused, RD409 `boundary_pending`, while the account's next boundary is at or before today and
       still undecided. So a promise never comes from a stale boundary, catch-up after `JOBS_OFF` included.
     - At the mark, one predicate, `billing.cut_due`, decides the cut for both the run and `lines_for`. The newest
       choice by the mark must be an `upgrade`. Its `applies_on` must be at or before the mark and after the
       period's start. And `is_upgrade` must still hold at the mark. Terms or a tenant price lowered after the
       choice make the cut wait for the next start, in the tenant's favour, never as a credit.
   - **No automatic refund on suspension or closing (L4).** Finance credits and refunds by hand, under decision 8.
   - A vehicle pays for a period at most once: `unique (vehicle_id, period_id)`.
   - The trial is 30 days, once per tenant, starting no earlier than `billing.settings.billing_from`. That
     instant is null until staff set it at go-live, so tracking can run long before billing without a back-bill
     (Q18: a fresh trial for every tenant already tracking).
   - A tenant not active at a period's start gets a `skipped` period up to the first midnight it is active again.
     One pick decides a skip of any length, and that midnight is the tenant's new anchor.
6. **The account owns its transitions.** One internal procedure, `billing.account_settle`, applies credit and
   receipts, marks invoices paid, lifts the pause and recomputes `next_action_at`. Every money path calls it.
   - The lock order is the same everywhere: an approval row first when there is one, then the account row, then
     its invoices in period order, then receipts in id order. A path that needs two accounts locks both in
     `tenant_id` order first.
   - The receipt job claims its payment rows `for update skip locked` before any account. No path locks an
     account and then a payment, or an account and then an approval.
7. **The overdue drop waits for Rada's own money, and only for it.** An invoice's steps and its pause count from
   its clock day, a stored generated column: the later of its due date and its issue day, so a late issue never
   pauses an owner who had no time to pay. The pause, 14 days on at 08:00 Nairobi, applies only when intake has
   drained past that instant:
   - no billing inbox row from before it is unprocessed;
   - every collection payment from before it has a receipt. A payment with no receipt cannot say whose it is, so
     it holds every pause;
   - none of this tenant's receipts from before it is waiting for verification or approval. A receipt that names
     its tenant holds only that tenant's pause.

   A pause blocked for an hour is a check, so a block is never silent.
8. **Staff actions go through one approval engine, with the rules as data (Q15b).**
   - **The model.** Each action is a registered row in `billing.approval_actions`, with whether it moves money and
     the permission its requester and deciders hold. Each has a rule: how many other staff must approve, the day
     bound below which nobody else is needed, and a delay. Adding an action takes a seed row, a branch in the
     dispatch and its `_apply`, with no dynamic SQL. The engine moves to `core` when a non-billing action
     registers.
   - **Who counts.** The requester never counts. The bound sums the requester's movements for the tenant on the
     Nairobi day, so splitting gains nothing, and it applies only to actions that move money. A request freezes
     its `needed`, so a later rule change never releases or strands it.
   - **One request per subject.** A receipt, an invoice or a rule has at most one pending request. While one
     waits, nothing else moves the subject, not even a movement below the bound.
   - **A request that did not apply sticks to its subject (SEC-31, SEC-32, SEC-33).** Until another request on the
     subject is applied by an action that ends runs, a rejected requester is refused on it, and after any reject,
     withdrawal or stale end every request waits for an approver. So money that did not apply never goes through
     on one person's word, whichever action is used. The engine enforces this from the subject's history, so no
     action's procedure has to remember it. Whether an action ends the run is data on the action
     (`approval_actions.ends_run`, with no default and fixed by trigger), so each new action has to choose. A refund
     does not end it: it leaves the receipt held, the state the run protects.
   - **Each apply re-checks.** It re-checks under its own locks. When the world moved, the request ends `stale`
     with the reason, and nothing is applied. An apply never raises for a business reason, so nothing waits for
     ever. The requester can withdraw.
   - **Changing a rule is itself an action** under the rule for rules, so nobody lowers a control alone.
     - A raise applies at once.
     - A lowering is announced to every staff admin and takes effect only after the lowered rule's own delay. The
       seed delay is 1 day, and the requester cannot shorten it.
     - The rule in force is the newest written among those begun, so a waiting lowering never undoes a later
       raise.
     - A count no eligible staff can meet is refused, both when the rule is set and when a request is made.
   - **The seed is starting data:** credit notes alone (Q15), money movements 1 other above KSh 2,500, rule changes
     1 other. Two detective checks, `solo_over_bound_1d` and `solo_over_bound_7d`, watch every action applied
     alone.
9. **M-Pesa money is verified on Rada's own call before it counts.** A receipt from the callback is `unverified`
   and not usable. It becomes `active` only on evidence that came back in a response to Rada's own authenticated
   call to Safaricom.
   - **Path P, Pull Transactions (the user's V).** A statement line with the same TransID, shortcode and amount
     verifies the receipt. A disagreeing line, or none after 48 hours, holds it. The same lines are the statement
     side of the daily reconciliation. Migration 0036.
   - **Path S, Transaction Status, is deferred to integration** as the reversal watch. Its answer arrives on a
     result route, so a result is accepted only for a `query_ref` Rada itself recorded as sent. Until then staff
     mark a reversal.
   - Until a path exists, no real tenant money is taken. The sandbox runs with `verify_mpesa` off, under a daily
     reconciliation by TransID, never by totals alone.
10. **The jobs are bounded and never stopped by one row.**
    - Each job takes at most 50 rows `for update skip locked` and returns counts. The worker repeats while a page
      is full.
    - Each row runs in its own subtransaction. A row that raises is set aside with its SQLSTATE and hint, retried
      with backoff, and counted.
    - **(draft 6) A set-aside account is a row in `billing.account_errors`,** shaped like `intake_errors` and keyed
      `(tenant_id, job)`, not columns on the account. Each job keeps its own row: its code, its hint, its attempts
      and when it first failed. While either row waits for its retry, every billing job skips the account, so one
      job never bills an account another has set aside. A later job (`verify`, migration 0036) joins by its own
      migration.
    - The procedures the jobs call open no subtransactions of their own, so a page never passes PostgreSQL's 64
      cached subxids. pgTAP asserts that, and (draft 6) worker's page test ran a full page of 50 accounts on a
      committed 0034 and stayed under the limit.
    - Reminders take accounts by `next_action_at`, so a page past the first is never starved.
    - `billing.job_invariants` writes nothing and is the gauge ops alert on.
11. **Gate what a tenant sees or starts, never what the platform records.** `billing.feature_enabled` is internal,
    with no grant. It is never called on ingest, the trip engine, the matcher, the inbox, notices or prunes. A
    paused or Basic tenant loses no data, and an upgrade shows its history at once.
    - It reads the features snapshot of the newest decided period that is not a skip, or the features that
      period's package has now.
    - So a feature added to a package applies at once, and one removed applies from the next period. The gap
      before the next period is decided is covered.
    - It never answers null.
12. **(draft 6) A function that calls another schema is plpgsql.** The repeatable files apply in one transaction in
    path order, so a fresh build creates `procs/billing` before `fleet` and `identity`. A `language sql` body is
    checked when it is created, so one that names a later schema stops the build. A plpgsql body is resolved at its
    first call. `db/REVIEW.md` states the rule, and `radactl db lint` checks it. The cost is that the planner
    cannot inline such a function. The hot helpers, `day_of` and `day_start`, call no other schema and stay
    `sql`.

## Consequences

- An invoice is reproducible: run again at any later time, the same boundary gives the same lines. A wrong one is
  credited, never rewritten, and the statement shows both.
- Each tenant's anchor falls where its own trial ended, so issue SMS spread over the month instead of piling onto
  the 1st.
- Staff edits reach each tenant at its own next period. The panel must say so, and `preview_next` shows the effect
  before a busy day.
- A tenant on a yearly package gets an invoice at each mark that bills an addition, about one a month at most, and
  each is due within 31 days.
- Suspension costs Rada the suspended days and the previous period's arrears (`skip_short_2d` shows the edge). A
  suspension over a mark costs nothing, because the block runs on.
- A forged confirmation can at worst hold one receipt `unverified` and delay that tenant's pause by up to 48 hours.
  It cannot pay an invoice.
- A control is lowered a day after its approval, not at once. In an incident staff raise controls, which is
  immediate.
- While only one active staff member holds `platform_settings`, no rule can change. The way out is a rule row in a
  reviewed migration, the user's call, named in ops' runbook.
- (draft 6) A tenant cannot change package on its boundary days from 00:00 until the run decides the boundary,
  about 20 minutes, nor while an incident stops the run. The panel shows `boundary_pending`, and the refusal fails
  closed.
- (draft 6) A package's rank is set once. A wrong rank needs a new package, and the panel's order is
  `sort_order`.
- (draft 6) Terms lowered after a promised upgrade delay it to the next start. The tenant pays nothing more for the
  wait, and Rada credits nothing.
- `btree_gist` must be allowed on the managed cluster and kept by the restore drill. It is a trusted extension in
  PostgreSQL 13 and later; ops confirms it for DigitalOcean.
- The ledger grows by one invoice per tenant per boundary with lines, and one line per vehicle per period. Every
  list is keyset-paged, and every job's read is driven by an indexed instant (`coalesce(next_mark_on,
  next_starts_on)`, `next_action_at`), not by the history.

## Rejected

- **A separate billing inbox.** It would lose the cross-ledger uniqueness of the TransID, so one payment could be
  both a fare and an invoice payment.
- **Pure arrears billing.** It contradicts Q2 (in advance), and makes the first bill arrive a period late.
- **Per-invoice payment references.** Partial and combined payments become harder to apply, and an owner with
  three open invoices pays three times. One account number with a Damm check digit is applied oldest first, and
  a typo fails the check instead of landing on another tenant.
- **A fixed rhythm: the anchor plus k periods.** It breaks on a changed period length and on a return from a skip,
  and a late run would have to recompute history. The stored chain records what was decided, and the exclusion
  constraint keeps it whole.
- **Computing periods on read.** The same objection, plus every read would depend on the terms in force at every
  past start.
- **Transaction Status alone.** It needs the result route, so integration, before any money is verified. Pull
  verifies on the call's own response, and gives the reconciliation for free.
- **Matching an invalid reference by nearness.** A held receipt is assigned by staff under the approval rule. Any
  nearness rule lets a payer choose whose invoice they pay.
- **A void state.** A credit note says the same and keeps the history, so there is nothing a void adds.
- **(drafts 4 and 5) Pro rata on every link,** instead of marks. It bills every link and unlink by the minute,
  which makes the invoice impossible to check by hand and turns each installation swap into a line. Marks keep
  "linked at the boundary" as the rule, and bound what a late link gains to one block.
- **(drafts 4 and 5) A 60-day lookback stretched to the period's length** (`greatest(lookback, period_days)`).
  Judging "new" per block bounds the gain without making a returning vehicle "not new" for a year.
- **(drafts 4 and 5) A hard-coded list of actions that need approval,** and a hard-coded wait before a lowering.
  The user asked for rules from the panel (Q15b). The engine keeps the count, the bound and the delay as data, and
  only the shape of the control is code.
- **(draft 5) A version on each rule row, without one request per subject.** Two staff could still both get a
  change to one rule approved. A pending request per subject also stops a held receipt being both assigned and
  refunded.
- **(draft 5) Superseding later-scheduled rule rows by update.** It needs a trigger exception on an append-only
  table. Ordering by `set_at` gives the same rule in force and keeps the table append-only.
- **(draft 5, SEC-31) A "must wait" flag that each action passes to `movement_open`.** Every receipt action would
  have to remember to pass it, and a new action could forget. The subject's own history answers the question once,
  in the engine.
- **(draft 5, SEC-31) Barring the rejected requester from deciding as well.** In a finance team of two, a held
  receipt would then have no one left to approve it. The rule as built still needs two people.
- **(draft 6) Reading the live `rank` at the mark,** as draft 5 did. One `packages_edit` holder could swap two ranks
  and turn every pending downgrade into a cut with a credit, or cancel a promised upgrade (PM-6, SEC-41).
- **(draft 6) Rank alone as the upgrade test.** A rank-99 package at KSh 0, or a tenant price of 0, would cut a paid
  period, credit the rest and then bill nothing (SEC-41 (3)). Rank plus the package's own terms is not enough
  either, because the tenant price is what the new period bills.
- **(draft 6) Working the promise out from a stale account row.** After `JOBS_OFF` the row lags the calendar, so the
  promise would name a boundary already passed (PM-7). Recomputing the chain inside `subscription_change` would
  duplicate the run, and a short refusal does not.
- **(draft 6) Set-aside columns on `accounts`** (`issue_error`, `issue_retry_at`, draft 5). The reminder job's
  error would overwrite the issue job's, and `set_aside_list` needs the code, hint, attempts and first time that
  `intake_errors` already keeps.
- **(draft 6) Building with `check_function_bodies` off.** A typo in any `sql` body, in every schema, would then
  surface only at its first call. **Ordering the repeatable files by dependency** would be a second graph to keep
  in step with every call; `alerts` already reads `billing`, and `billing` reads `fleet` and `identity`.

## Fool pass

Worker ran `the-fool` on the period model (PM-1 to PM-5), and security reviewed the drafts for money, races and
business logic (SEC-01 to SEC-30). Each attack became a rule or a pgTAP case.
- "Billing goes live and every tenant tracking for months gets a back-bill on day one." No account opens before
  `billing_from`, and the trial starts no earlier than it.
- "An outage delays issue past the due date, and the owner is paused the day the invoice arrives." Steps and pause
  count from the clock day, and a catch-up sends one "issued" SMS, not a burst. `issued_past_due` shows it.
- "Staff subscribe a tenant to a package whose terms start next month." `subscription_change` refuses it. A run
  that still finds none bills `basic` with an audit row, so the chain never stalls.
- "Two runs, or a hand-written row, overlap two periods." The exclusion constraint refuses it.
- "Ten open invoices from short periods mean ten reminders a day, each naming a different amount." Reminders follow
  one invoice per account, and the amount is everything due by the step's day.
- "A price edit committing at 23:59:59 lands on both sides of midnight." `from_at` is never in the past, and the
  run waits 15 minutes past `b`.
- "Unlink at 23:59 and relink at 00:01 to skip a period." The vehicle was linked during the previous block and was
  not new, so it is billed in arrears.
- "Split a large cash receipt into small ones below the bound." The bound sums the requester's day for the tenant,
  and `solo_over_bound_7d` sums the week across tenants.
- "Forge a confirmation for a TransID that never happened." Nothing becomes usable without Safaricom's own answer
  to Rada's call.
- "One poison payment stalls every tenant's intake." It is set aside alone, and the drain rule is per tenant once
  the receipt names its tenant. Only an unreceipted payment holds every pause, and `collection_unreceipted_5m`
  pages on it.
- (drafts 4 and 5) "On a yearly package, unlink a minute before each mark and relink after, and ride free." "New"
  is judged per block, so the vehicle pays from the second block on.
- (drafts 4 and 5) "Upgrade, downgrade and upgrade again to be credited twice." A cut ends the period, so the next
  upgrade meets a new period with no mark passed. There is one cut per period, by trigger, and
  `cut_credit_mismatch` checks the figure.
- (drafts 4 and 5) "Set refunds to need nobody, refund, and set it back." A rule change needs another staff admin,
  the bound never applies to it, and a lowering waits a day after an announcement to every admin.
- (draft 5) "Ask for a refund of credit, let the next invoice spend it, then get the refund approved." The pending
  refund is reserved from the moment it is recorded, and the apply re-checks the free amount.
- (draft 5) "Approve a lowering for next week, then watch it undo today's emergency raise." The newest rule
  written wins.
- (draft 5) "Suspend a tenant for a minute over a mark to drop that block's additions." The block runs on across a
  mark that decided nothing.
- (draft 6) "Swap two packages' ranks so every pending downgrade becomes a cut with a credit." The rank is fixed
  after insert, and the cut reads the frozen `kind`, never the live rank.
- (draft 6) "Create a rank-99 package at KSh 0, or set the tenant's price to 0, choose it, and be credited the rest
  of a yearly period." `is_upgrade` needs the tenant's daily price to be at least the running one, at the choice
  and again at the mark.
- (draft 6) "Promise an upgrade, then lower its terms before the mark." The mark re-checks the price, and the cut
  waits for the next start.
- (draft 6) "Choose during a catch-up, against a boundary the run has not reached." `boundary_pending` refuses.
- (draft 6) Nine broken copies of `is_upgrade`, `cut_due` and the package guard were each caught by a pgTAP case.
  Among them were rank `>=`, price `>`, the kind ignored and the rank left editable.
- Not tested in pgTAP: two sessions racing, which needs the two-session harness. The lock order is argued here.
