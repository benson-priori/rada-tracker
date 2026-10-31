# Billing spec (draft 6, 2026-10-27)

Draft 6 folds what the 0034 build decided, in `docs/handoffs/drafts/billing-0034/` and its sibling folders. No
product question is open; the user's decisions are on the board (SEC-39 (a), SEC-41 (4) alert only, the solo price
cut, invoice extension and feature addition).
- 2: `billing.account_errors` replaces `accounts.issue_error` and `issue_retry_at`, keyed `(tenant_id, job)`
  (security's N7). The build choices are in 2's new list. Subscriptions freeze `kind` and `applies_on`. Packages
  gain `sort_order`, and `rank` is fixed (SEC-41 (1) and (2)).
- 3.6: the cut is one `billing.cut_due`, with `billing.is_upgrade` requiring the daily price (SEC-41 (3)), and
  `boundary_pending` (worker's PM-6 and PM-7).
- 6.1: 050 as built (one SMS per catch-up, marks included; `decided` counts marks; `paybill_unset`;
  `account_no_taken`; the audit rows; L7 proved).
- 6.4: 33 names, with the ten `_7d`/`_1h` rows and their indexes.
- Adapters' SEC-39 and SEC-40 (5.1): advertising a paybill takes two staff members. `083`'s true is the ask, and
  `087 core.collection_shortcode_advertise_approve(p_actor uuid, p_shortcode text, p_approve boolean, p_reason text,
  p_version integer)` (rada_api) is the approval. The proof is a `daraja_billing` collection payment, checked at
  the ask and at the approval. The setup account takes part in neither pair. `collection_shortcode_t` gains
  `advertise_asked_by`, `advertise_asked_at`, `advertise_approved_by` and `advertised_at` at its end. New RD409
  hints: `shortcode_unproven`, `advertise_asked`, `advertise_not_asked`.
- Functions that call another schema are plpgsql (REVIEW.md:30). A fresh build applies `procs/billing` before
  `fleet` and `identity`, so a `language sql` body that names them fails at creation. App's `radactl db lint` rule
  checks it.
- New hints for errors.md: `account_no_taken`, `invoice_paid`, `boundary_pending`, `sort_order_invalid`, and
  adapters' three above.
- SEC-42, folded after 0034 landed (migration 0038, landed 2026-10-27 night): a staff account counts as a person
  only 72 hours after its last reset (section 5's approval engine). New RD403 `staff_untrusted` from
  `movement_open`, `approval_decide` and money in's four shortcode asks and decisions.
- App's procedures as built: 070 writes the frozen promise from `change_applies_on` (179); 072 `invoice_extend`
  refuses a paid invoice (RD409 `invoice_paid`) and dates beyond the boundary plus 366 days (`day_invalid`); 074
  `preview_next` counts only accounts with lines toward `p_limit`; 170 `package_upsert` takes `p_sort_order`, and
  `p_rank` on create only.

Draft 5 took two reviews of draft 4, with no product question in either (`requests-to-db.md`, top):
- security's third pass, SEC-22 to SEC-27 (`docs/reviews/2026-10-26-security-billing-spec.md` section 10), and
  its early pass on adapters' 0034 block, SEC-28 to SEC-30 (section 11);
- app's consumer review, D1 to D5.

What changed, by section:
- 2: `accounts.block_from` (SEC-27). The engine's tables gain `approval_actions.permission` and `version`,
  `approvals.subject` and the end states `stale` and `withdrawn`. `tenant_prices.price_cents` may be null, which
  clears an override (D3). Adapters' `receipts.refunded_cents` also reserves pending refunds (SEC-24).
- 3.1 and 3.6: "new" is judged per block (SEC-23). A mark covers every block since the last boundary that decided
  (SEC-27).
- 5.3: `billing.allocation_add`, the one place a receipt's and an invoice's counters move (adapters' question). It
  ties each allocation to an active receipt of the invoice's tenant, with a deferred trigger and a guard line as
  backstops, and the new check `allocation_misplaced` (SEC-28). A retired Rada number is never a tenant's target.
- 5.7: the bound applies only to actions that move money (SEC-22). `_apply` re-checks under its locks and ends a
  stale request; the requester can withdraw; one pending approval per subject (SEC-24). The rule in force is the
  newest one written, so a delayed lowering never undoes a later raise (SEC-25). The delay is staff data on the
  rule, a lowering waits it, and `approvers_unavailable` is checked at request (SEC-26). Rule changes carry a
  version, and one is pending per action (D2).
- 7 and 7.1: `settings_get` (D1), `tenant_prices_list` and the prices on `account_t` (D3), the stale names fixed and
  path S deferred (D4), and nullability, order and payload keys (D5).
- 8: the gates land with no stepped change (D4, B5). 11: tests for each.

Draft 5's second set, the same day, takes adapters' billing procedures as drafted (their README choices 21 to 33)
and security's review of them (review section 13). Neither raised a product question.
- 2: a `pending` receipt may have no tenant and may go to `reversed` (adapters' two amendments). `approval_rejected`
  is listed as a hold reason. `approval_actions.ends_run` is new, fixed by N2's trigger (SEC-33).
- 5.2: the account text is trimmed, then must be exactly 6 ASCII digits. Nothing is stripped to make a number
  (SEC-29).
- 5.7: `movement_open` refuses a pending subject before it decides to apply at once (adapters' item 29). Since the
  subject last applied, a rejected request's requester is refused, and any reject, withdrawal or stale end makes
  every request wait for another approver (SEC-31, SEC-32). An applied refund does not end that run, because the
  receipt stays held (SEC-33).
- 6.2: the receipt job's anti-join stays, with a point to revisit. 6.4: `collection_duplicate_mismatch` is new
  (security's 32(b)).
- 7 and 7.1: adapters' hints, payload keys and `_apply` names.

Draft 4 takes the user's answers to V (Pull), Q15b (an approval engine, with rules as data), Q18 (a fresh trial) and
Q19 (periods of any length, with mid-period rules now), and the long-period rules L1 to L7, all as recommended
(2026-10-27, section 1). It also takes:
- security's second pass, SEC-14 to SEC-21 (`docs/reviews/2026-10-26-security-billing-spec.md` section 9);
- app's consumer review of draft 3, B1 to B6: exact parameters and a named row type for every procedure (7.1), and
  `BillingJobs` in section 13.

What changed, by section:
- 1: V, Q15b, Q18, Q19 and L1 to L7 answered.
- 2: `period_days` 1 to 366; `due_days` 0 to `least(period_days, 31)`; periods store `period_days`, `mark_days` and
  `features`; `accounts.next_mark_on`; invoices are one per boundary, with `boundary_on` and a stored `clock_on`;
  lines gain `from_on`, `to_on` and kind `addition`; the approval engine's four tables replace `billing.approvals`.
- 3.6 (new): marks inside long periods, the upgrade cut, additions.
- 5.7: the approval engine. 6.4: `solo_over_bound_1d` (renamed) and `solo_over_bound_7d` (new).
- 7 and 7.1: `feature_enabled`'s rule (SEC-18, B4), the engine's procedures, every signature and row type.
- 9: the issued SMS's amount (SEC-20). 11 to 14: tests, the split, gate notes.

Draft 3 took the user's answers, relayed by app (`requests-to-db.md`, top):
- **Packages are admin data, the period included.** Each package has a name, a price, its features and a period
  of any number of days, all set by staff. Each tenant bills on its own cycle, from its own anchor. Every rule
  written for "the 1st" now reads "the start of the tenant's next period" (sections 3 and 4).
- Q7 (the seed packages), Q8b (plain statements, no VAT shown), C3, A3 and D1 as written, Q14 as proposed.
- Q15: one finance staff member may issue a credit note alone.
- Q16: a tenant suspended or closed at the start of a period gets no invoice for it.

It also takes:
- worker's V1 and adapters' answer on SEC-03: `status()` is asynchronous. Section 5.2 now names two ways to verify,
  Pull Transactions and Transaction Status, and the user chooses (V, section 1);
- worker's L7: the procedures the jobs call open no subtransactions of their own (section 6);
- worker's pre-mortem of the period model with `the-fool`, PM-1 to PM-5 (`requests-to-db.md`, worker's billing
  heading):
  - a billing start instant, a pause floor and one "issued" SMS per catch-up (PM-1);
  - a question on long periods (PM-2);
  - no subscription to a package without terms (PM-3);
  - an exclusion constraint on the chain (PM-4);
  - reminders for everything due (PM-5).

Draft 2 took:
- worker's review BW-1 to BW-4 and L1 to L6;
- security's review, SEC-01 to SEC-13. SEC-11 needed no change.

Owner: db (`db-owner(a)`), leading by the user's decision of 2026-10-26. Reviewers:
- worker: the jobs, the reliability review, and `the-fool` on the period model;
- adapters: intake, the templates, and the Pull method if the user chooses it;
- app: the consumer review and the `rada/billing` wrappers;
- ops-and-security: the money, race and business-logic review, then alerts, the invariant gauge and the runbook.

No HTTP route is in scope: integration is still deferred, and the staff panel's routes come later from the same
procedures. This spec covers the SQL, the worker's jobs, the wrappers' shapes and the templates.

## 1. Decisions this rests on

From the user (2026-10-26):

| # | Rule |
|---|---|
| P | Packages are staff-edited and audited: name, price, features and a period of any number of days. Each tenant bills on its own cycle, from its own anchor |
| Q1 | Trial: 30 days from the tenant's first vehicle link, once per tenant. The first billed period starts when the trial ends |
| Q2 | In advance, at the start of each of the tenant's periods (00:00 Nairobi): each vehicle with a live tracker at that moment, at its package's price. A vehicle linked mid-period is free until the next period starts (C3 limits this). No pro-rating, no refunds |
| Q3 | Due `due_days` after the period starts: package data, seeded at 7 |
| Q4 | SMS on issue, 2 days before due, on the due date, then 3 and 7 days after, never in quiet hours. The five messages are accepted as written (adapters, 2026-10-26) |
| Q5 | 14 days after due, the tenant drops to Basic's features until it pays. Tracking and trip counting never stop, and nothing is deleted. Staff can extend a due date. Full suspension stays a staff decision |
| Q6 | Package changes apply from the tenant's next period |
| Q7 | The seed: Basic; Standard adds `payments`, `alerts` and `reports`; Premium adds `learned_places`, `remote_commands` and `reports_csv` to Standard. CAN fuel comes later. Staff can change all of it |
| Q8 | The price is what the tenant pays. Invoices are plain statements with no VAT line, and eTIMS comes later |
| Q9 | Rada's own paybill, with the reference as the account, matched automatically; finance staff also record cash or bank payments |
| Q10 | One staff-set price per tenant per package, audited, from the tenant's next period |
| Q14 | During the trial, the chosen package's features, or Standard's if none was chosen |
| Q15 | One finance staff member may issue any credit note alone, audited |
| Q16 | A tenant suspended or closed at the start of a period gets no invoice for it, nothing on record |
| C3 | Security's rule (section 3.1) |
| A3 | A fare paid into Rada's paybill is reversed to the payer within 7 days, and Rada bears Safaricom's charge |
| D1 | M-Pesa's time counts, and one function gives a tenant's period at any moment (section 4) |

Answered by the user, 2026-10-26 (relayed by app, `requests-to-db.md`):

| # | Rule |
|---|---|
| V | Pull Transactions (path P, migration 0036). The user still applies to Safaricom and names the nominated number; no real tenant money until then. Path S stays for the reversal watch, with integration |
| Q15b | "Any, think deeper instead of hard-coding or restricting, we set rules from admin panel": one approval engine, rules as data, set by Rada's staff admin (`platform_settings`), never a tenant (5.7). The seed is starting data (SEC-14) |
| Q18 | Yes: every trial starts no earlier than `billing_from` (3.3) |
| Q19 | Periods of any number of days, with the mid-period rules designed now (3.6) |

Answered by the user, 2026-10-27, each as db recommended (relayed by app, `requests-to-db.md` top; board
Decisions):

| # | Question | Rule |
|---|---|---|
| L1 | A vehicle added inside a long period | it pays from the next mark to the period's end, by the day (3.6) |
| L2 | An upgrade inside a long period | at the next mark the old period ends; its unused days are credited, rounded down; a new period starts on the new package. At most one cut per period |
| L3 | A downgrade inside a long period | from the next period, no refund |
| L4 | Suspended or closed inside a paid long period | no automatic refund; finance may credit and refund by hand, under 5.7 |
| L5 | The mark | 30 days, staff-set 7 to 31, frozen on each period |
| L6 | The due date of a long invoice | at most 31 days after its boundary |
| L7 | A guard on the length | 1 to 366 days |

db's design calls, which the user can overrule:
- **Billing SMS and the tenant's daily cap.** Billing SMS do not count toward the tenant's daily SMS cap. They do
  count toward the platform's notice share. A tenant whose alerts used up its cap still gets its invoice.
- **When reminders go out.** Reminder steps fall due at 08:00 Nairobi on their day, not at 06:30 alongside the
  night's alerts.
- **After a suspension, billing restarts at the first midnight the tenant is active again** (Q16, section 3.4).
  That is a new anchor. The suspended days are never invoiced, and the day of reactivation is free.
- **A package or price edit applies from each tenant's next period**, never to a running one (app's point (a),
  section 3.5).
- **No floor on the period** (app's point (b), section 3.5). `due_days` can never exceed `period_days`, and
  reminders follow one invoice per account, so a short period never multiplies reminders.
- **No VAT data until eTIMS.** When it comes, the VAT treatment joins the package terms and is fixed at each
  period's start, like the price.
- **`basic` and `standard` are fixed codes.** `basic` is the fallback and `standard` the trial default, so they
  can be edited but never deactivated.
- **Billing has a start (PM-1).** `billing.settings.billing_from` is null until staff set it at go-live, and no
  account opens before it. So tracking can go live long before billing without a back-bill on day one.
- **No invoice can pause an owner who had no time to pay it (PM-1).** The overdue steps and the pause count from
  the later of the due date and the issue day.
- **A lowered control waits a day (SEC-26, draft 5).** The seed gives every action's rule a `delay` of 1 day: a
  lowering, once approved, takes effect a day later, after `billing.approval_rule_lowered` has gone to every
  `platform_settings` holder. A raise applies at once. Staff can change the delay like any other part of a rule.

## 2. Model

Schema `billing` (created in 0001), plus one table in `core` and one in `tenancy`. Migration **0034** holds the
tables, the two changes to payments in section 5.1, and everything except verification. Verification is
migration **0036**, after the user's answer to V.

| Table | Holds | Key rules |
|---|---|---|
| `core.collection_shortcodes` | Rada's own paybills and tills | `shortcode` primary key (`^[0-9]{5,7}$`), `kind` (paybill or till), `label`, `advertised` (whether SMS name it), `added_by`, `added_at`, `retired_at`, `retired_by`, `retire_approved_by`. Never deleted. Retiring one (SEC-13: a mistaken entry) needs a second staff member. Routing uses the row in force at the payment's `trans_time`. A retired number never becomes a tenant's target, and is never listed again (adapters' choice 14, which security backs) |
| `billing.features` | the feature keys | `key` primary key (`^[a-z][a-z0-9_]{1,30}$`), `description`. `feature_enabled` refuses an unknown key, so a typo fails in a test, not silently |
| `billing.packages` | the packages staff define | `code` primary key (`^[a-z][a-z0-9_]{1,30}$`), `name`, `rank` unique (1 to 99), `active`, `version`. Never deleted. `basic` and `standard` are seeded and cannot be deactivated |
| `billing.package_terms` | a package's price, period and due days, from an instant | `(package_code, from_at)` primary key; `price_cents` 0 to 10,000,000 per vehicle per period; `period_days` 1 to 366 (Q19, L7); `due_days` 0 to `least(period_days, 31)` (L6);
`set_by`, `set_at`. `from_at` is never earlier than `now()` when written, so the past cannot change |
| `billing.package_features` | which keys a package has | `(package_code, feature)` primary key, both foreign keys. Applies at once |
| `billing.accounts` | one per billed tenant | `tenant_id` primary key; `account_no` unique, 6 digits: 5 random digits, the first nonzero, then a Damm check digit; `next_starts_on` (the date the next undecided period starts); `next_mark_on` (the next mark of the tail billable period, null when none is left, 3.6); `block_from` (the start of the tail period's current block: its start, or the last mark that decided; a mark passed while the tenant is not active leaves it, SEC-27); `restricted_since`, `restricted_for` (the invoice); `next_action_at` (the instant of the next reminder step or pause, null when nothing is open; BW-4); `version` (moved only by `subscription_change`, so a payment never makes a choice stale). A set-aside account is a `billing.account_errors` row |
| `billing.periods` | each tenant's periods, end to end | below |
| `billing.account_errors` | accounts a billing job could not process (BW-1, security's N7) | `(tenant_id, job)` primary key, `job` `issue` or `remind`; `sqlstate`, `hint`, `attempts`, `first_at`, `last_at`, `retry_at`. One row per job, so neither job's failure hides the other's. Both jobs skip the account while either job's row waits for its `retry_at`, and a job's row goes once that job processes the account |
| `billing.intake_errors` | collection payments the receipt job could not take (BW-1) | `payment_id` primary key; `sqlstate`, `hint`, `attempts`, `first_at`, `last_at`, `retry_at` |
| `tenancy.tenant_status_log` | each tenant status from an instant (BW-3) | `(tenant_id, from_at)` primary key; `status`; append-only. Written by `tenancy.tenant_set_status` in its own transaction (signature unchanged), and backfilled at migration with each tenant's current status from `created_at`. `tenancy.status_at(p_tenant, p_at)` reads it |
| `billing.subscriptions` | the package chosen, from an instant | `(tenant_id, from_at)` primary key; `package_code`; `set_by`, `set_at`. `from_at` is `now()` when written |
| `billing.tenant_prices` | Q10's per-tenant prices | `(tenant_id, package_code, from_at)` primary key; `price_cents` (null clears the override: the package's terms price applies again from `from_at`, D3), `reason`, `set_by`, `set_at`. `from_at` is never earlier than `now()`. Append-only |
| `billing.settings` | the enforcement numbers, one row | `trial_days` 30 (0 to 90), `reminder_days` `{-2,0,3,7}` (relative to due), `pause_after_days` 14, `reminder_at` 08:00, `mark_days` 30 (7 to 31, L5), `flag_bound_cents` 250,000 (the solo checks, 6.4), `issue_settle` 15 minutes (SEC-05), `new_lookback_days` 60 (C3, 30 to 366), `verify_mpesa` true (SEC-03), `billing_from` null (PM-1: no account opens while null or before it; set by `billing_from_set`, never moved once passed), `version`. These apply when an action is taken, never to an issued invoice |
| `billing.approval_actions` | the registered approvable actions (5.7) | `key` primary key, `label`, `moves_money`, `permission` (what a requester and a decider hold: `customer_billing_edit`, or `platform_settings` for `approval_rule`), `version` (moved by each rule row applied, D2), `ends_run` (boolean not null, no default: whether an applied request of this action ends its subject's run of requests that did not apply, 5.7, SEC-33; false only for `refund`, which leaves the receipt held). Seeded: `credit_note`, `receipt_record`, `collection_record`, `receipt_assign`, `receipt_reassign`, `refund`, `approval_rule`. Never deleted. A trigger fixes `key`, `moves_money`, `permission` and `ends_run`, so only `label` and `version` move (security's N2: SEC-22 rests on `moves_money`, who decides on `permission`, and SEC-31's bar on `ends_run`) |
| `billing.approval_rules` | each action's rule, from an instant | `(action, from_at)` primary key; `approvals_needed` 0 to 3 (other staff; the requester never counts); `above_cents` (0 to 10,000,000,000; the day sum at or below which nobody else is needed; 0 by check when the action moves no money, SEC-22); `delay` (0 to 7 days: how long a lowering of this rule waits once approved, SEC-26); `set_by`, `set_at`. Append-only. The rule in force at `t` is the row with the newest `set_at` among those with `from_at <= t` (SEC-25) |
| `billing.approvals` | one request under a rule | `id`, `action`, `tenant_id` (null for `approval_rule` and a held receipt), `amount_cents` (null for an action that moves no money), `subject` (what the request changes: `receipt:<id>`, `invoice:<id>` or `rule:<action>`; `unique (subject) where state = 'pending'`, SEC-24 and D2), `ref_id` (the typed row waiting, itself `pending`, or null), `payload jsonb` (what apply needs that no typed row holds, 7.1), `requested_by`, `requested_at`, `needed` (frozen at request), `state` (`pending`, then once `applied`, `rejected`, `stale` or `withdrawn`), `stale_reason` (the hint of the failed re-check, only when `stale`), `decided_at`, `version`. A partial index on `(subject, decided_at)` over every ended row (`state <> 'pending'`) serves SEC-31's read (5.7) |
| `billing.approval_votes` | each decision on a request | `(approval_id, staff_id)` primary key; `approve`, `reason`, `at`. Append-only |
| `billing.refunds` | money returned to a payer (SEC-08) | `receipt_id`, `amount_cents` > 0, `mpesa_reference` unique, `state` (`pending`, `applied` or `rejected`, decided once), `recorded_by`, `recorded_at`, `decided_at` (adapters' block). A refund adds to its receipt's `refunded_cents` when it is recorded, pending or not, and gives it back when rejected, so a pending refund is reserved (SEC-24) |
| `billing.reconciliations` | the daily check against the paybill statement (SEC-03) | `day` primary key (Nairobi), `receipts`, `amount_cents`, `statement_receipts`, `statement_amount_cents`, `by_user`, `at`, `note` |
| `billing.statement_lines` | Pull's view of Rada's paybill (path P, 0036) | `trans_id` primary key; `shortcode`, `amount_cents`, `trx_at`, `bill_ref`, `kind` (the provider's type, lowercased), `pulled_at`, `conflict_at`, `payment_id`. Append-only, except `conflict_at` and `payment_id`, each set once: `conflict_at` when a later pull disagrees, `payment_id` once the collection payment of its TransID exists. No phone number or name is kept. `billing.statement_pulls` holds each paybill's pulled-through mark, which only moves forward |
| `billing.invoices` | one per billed period with lines | below |
| `billing.invoice_lines` | one per vehicle per period billed | below |
| `billing.receipts` | money in: M-Pesa, cash, bank | below |
| `billing.allocations` | receipt to invoice, append-only | below |
| `billing.credit_notes` | corrections | below |

**`billing.periods`**:
- Columns: `id`, `tenant_id`, `starts_on`, `ends_on` (dates; a period runs from 00:00 Nairobi on `starts_on` to
  00:00 on `ends_on`), `kind`, `package_code`, `unit_price_cents`, `due_days`, `period_days`, `mark_days`,
  `features text[]` (the package's keys at its start, for `feature_enabled`), `cut_reason`, `skip_reason`,
  `decided_at`. `period_days`, `mark_days` and `features` are frozen at the start, like the price.
- `kind` is one of:
  - `trial`;
  - `billable`, with the package, unit price and due days in force at its start;
  - `skipped`, with `skip_reason` `tenant_suspended` or `tenant_closed` (Q16).
- `unique (tenant_id, starts_on)`, `unique (tenant_id, ends_on)`, `check (ends_on > starts_on)`.
- `exclude using gist (tenant_id with =, daterange(starts_on, ends_on) with &&)` (PM-4). This needs the extension
  `btree_gist`, created in 0034 as 0001 creates `pgcrypto`. So an overlap is refused by the database, not only by
  the procedures.
- Each period is inserted at `accounts.next_starts_on`, under the account lock, and moves it to `ends_on`. So a
  tenant's periods run end to end, with no gap and no overlap.
- Immutable, by trigger. Two exceptions, each only on the tail (`ends_on = accounts.next_starts_on`, PM-4):
  - a `skipped` row's `ends_on` grows while the skip lasts (3.4);
  - a `billable` row's `ends_on` moves earlier, once, to one of its own marks, with `cut_reason = 'upgrade'` (3.6).
    The trigger refuses any other new end, and a second cut.

**`billing.invoices`**:
- Columns: `id`; `tenant_id`; `period_id` (the period holding the boundary); `boundary_on` (the period's start or
  one of its marks); `number`; `status`; `issued_at`; `due_on` (date); `clock_on date generated always as
  (greatest(due_on, billing.day_of(issued_at))) stored` (SEC-21: the one source for the overdue steps, the pause,
  `next_action_at` and `pause_on`); `total_cents`, `credited_cents`, `paid_cents` (bigint, up to 10,000,000,000);
  `reminded_step`; `version`.
- **One invoice per boundary with lines,** a period's start or a mark: `unique (tenant_id, boundary_on)`. A period
  of under 60 days has no mark, so it has at most one invoice, as before. `unique (id, tenant_id)` carries the
  composite foreign keys of allocations and credit notes.
- `number` is `RD-` plus the start's year and a sequence, e.g. `RD-2026-000042`. It is unique and shown in the app
  only; it is never sent by SMS, because it is phone-shaped.
- A billable period with no lines has no invoice. Trial and skipped periods never have one.
- `status` is `open` or `paid`. There is no void: a correction is a credit note (C2).
- Checks: `total_cents > 0`; `credited_cents + paid_cents <= total_cents`; `status = 'paid'` exactly when
  `credited_cents + paid_cents = total_cents`.

**`billing.invoice_lines`**:
- Columns: `invoice_id`, `tenant_id`, `vehicle_id`, `plate` (at issue), `period_id` (the period billed), `kind`,
  `package_code`, `from_on`, `to_on` (the stretch paid for; `to_on` is the period's end when billed), `amount_cents`.
- `kind` is `advance`, for the invoice's own period from its start; `arrears`, for the period before it (C3); or
  `addition`, from a mark inside the period (3.6).
- `unique (vehicle_id, period_id)`: a vehicle pays for a period at most once, whichever line carries it, and a
  vehicle billed in a period is covered to its end. A vehicle belongs to one tenant for life
  (`fleet.vehicles.tenant_id`), so this is the whole rule.
- Lines are immutable: a trigger refuses update and delete.
- Invoices change only through the procedures in section 7, and only in `status`, `credited_cents`,
  `paid_cents`, `due_on`, `reminded_step` and `version`. A trigger refuses any other change.

**`billing.receipts`**:
- Columns: `id`, `tenant_id` (null until resolved), `method` (`mpesa`, `cash` or `bank`), `payment_id` (unique,
  references `payments.payments`, for M-Pesa only), `reference` (the M-Pesa TransID or the bank reference),
  `account_ref` (as typed), `amount_cents`, `allocated_cents`, `refunded_cents` (pending and applied refunds), `paid_at`
  (M-Pesa's time, or the date staff give), `received_at`, `state`, `hold_reason`, `verified_by` (`pull`, `status` or
  `off`), `verified_at`, `recorded_by`, `version`. By check, `allocated_cents + refunded_cents <= amount_cents`, and
  only an `active` receipt has allocations; what is left is the receipt's free amount.
- `state` is one of (SEC-08):
  - `unverified`: M-Pesa money waiting for verification (SEC-03, 5.2). It is not usable;
  - `pending`: a staff entry waiting for its decision (SEC-02), cash or bank from `receipt_record` or M-Pesa from
    `collection_record`. Every staff entry is written `pending` first, then decided at once or on approval
    (adapters' choice 23). It is not usable. A staff M-Pesa entry whose account text names nobody has no tenant;
  - `held`, kept for staff: `reference_invalid`, `wrong_door`, `time_out_of_bound`, `unverified_failed`,
    `approval_rejected` or `staff_hold`;
  - `active`, usable;
  - `reversed`, the M-Pesa reversal confirmed.
- **The state machine:**
  - `unverified` goes to `active` or `held`;
  - `pending` goes to `active` (cash or bank), or to `unverified` (M-Pesa; `active` while `verify_mpesa` is off). It
    goes to `held` when it is rejected, kept for evidence as `approval_rejected`. An approved M-Pesa entry is also
    held when it was recorded for nobody, when its account text no longer names the tenant it was recorded for, or
    for the receipt job's own reason. So an approver never releases money to a tenant they did not see;
  - `pending` goes to `reversed` when a staff M-Pesa entry's payment is reversed while it waits;
  - `held` goes to `active` by assignment;
  - `active` goes to `reversed`;
  - `active` moves between tenants only by reassignment (SEC-07);
  - refunds never change the state: they are rows in `billing.refunds`.
- A reversal confirmed on a receipt already refunded in full is recorded and unwinds nothing (SEC-08).
- Allocations plus refunds never exceed the amount.
- `unique (method, reference)`, so a bank slip cannot be recorded twice.

**`billing.allocations`**:
- Columns: `id` (bigint identity), `receipt_id`, `invoice_id`, `tenant_id`, `amount_cents` (non-zero; negative
  releases an earlier allocation), `reason` (`settle`, `credit_release`, `reversal` or `reassign`), `created_at`.
- Append-only, by trigger. For each invoice and each receipt, the running sum is never negative. A receipt's
  allocations never exceed its amount. `invoices.paid_cents` and `receipts.allocated_cents` equal their sums, both
  moved by `billing.allocation_add` (5.3) in the same statement as the row, and checked by the invariant job.

**`billing.credit_notes`**:
- Columns: `invoice_id`, `tenant_id`, `amount_cents` (> 0), `reason`, `created_by` (null only for the system's
  `period_cut` note, 3.6, by check), `created_at`.
- A staff note goes through the engine (5.7, action `credit_note`, seeded at 0 other approvers, so Q15 holds). The amount is never more than `total_cents -
  credited_cents`.
- If a credit leaves the invoice overpaid, the surplus is released from its newest allocations back to their
  receipts, and becomes the tenant's credit.

Every table has forced RLS on `tenant_id` where it has one, as in every other module. `core.collection_shortcodes`,
`billing.features`, `billing.packages`, `billing.package_terms`, `billing.package_features`, `billing.settings` and
`billing.statement_lines` are platform tables with no tenant column, like `alerts.settings`.

### Choices made at the 0034 build (draft 6)

1. **Every staff movement writes an approvals row.** One that applies at once is written `applied`, with `needed` 0
   and `decided_at` stamped at the request. The day sum ("applied or pending") and the solo checks then read one
   table, and `approvals_list` shows every movement. `movement_open` still returns null for "apply now".
2. **`decided_at` is stamped by a trigger with `clock_timestamp()`,** on insert of an ended row and on every end,
   so several ends on one subject in one transaction keep their order. A request ends once, and keeps what was
   asked.
3. **Set-aside accounts are `billing.account_errors` rows** (the table above), shaped like `intake_errors`.
   `set_aside_list` shows each as kind `account_issue` or `account_remind`, with the tenant id as the ref (a
   payment is kind `payment`). Clearing either account kind clears both rows, audited as `{kind, ref, cleared[]}`.
4. **A line is written only for a positive amount.** A package may cost 0, so a period at price 0 writes no line
   and no invoice, and `link_unbilled` ignores periods with `unit_price_cents = 0`.
5. **`reminded_step` is -32 until a step is sent.** Steps run from 31 days before due to 90 after, so -32 is below
   every step, and `invoice_t` keeps it not null.
6. **The seed's terms and rules start at 2026-01-01 00:00 Nairobi** with no `set_by`. A staff row never starts
   before it was written, by a check that exempts only the seed (`set_by is null`).
7. **Guards a procedure would also check are made constraints:**
   - a period is inserted only at its account's `next_starts_on`;
   - an account's `next_starts_on` moves only to its last period's end;
   - an invoice's `due_on` only moves later, stamping `last_extended_at`, and `reminded_step` only moves forward;
   - `billing_from` never moves once it is within `issue_settle` of now (RD409 `billing_started`);
   - a rule's `above_cents` is 0 for an action that moves no money, through a key on `(action, moves_money)`;
   - a package keeps its code and `rank` (RD403 `billing_immutable`).
8. **`billing.append_only()` is defined once in 0034,** with the schema in its message, and the adapters' block
   uses it.
9. **A trigger on `tenancy.tenants` writes the status log,** at creation (from `created_at`) and at every status
   change (from `clock_timestamp()`), whichever path makes it. So `tenant_set_status` is unchanged, and two
   changes in one transaction never collide on the key. The log is under forced row level security, so the
   trigger turns the bypass on for its one insert and restores the caller's setting at once. A function-level
   `SET` needs a superuser (ADR-0025).
10. **Helpers:** `core.text_unsafe()` (the one class of characters nobody should be shown unmarked: control,
    format, bidi, zero-width, soft hyphen and tag), which `billing.text_ok` refuses in staff-typed text and
    `core.display_text` marks in payer-typed text; `billing.credit_add`
    (the one writer of credit notes, a system one with `created_by` null), `billing.owed_by`,
    `billing.terms_for`, `billing.is_upgrade` and `billing.cut_due`. Each is one function, so its rule changes in
    one place.

### Invariant matrix

| Invariant | Enforced by | Strength |
|---|---|---|
| A tenant's periods run end to end, with no gap or overlap | each inserted at `next_starts_on` under the account lock; `unique (tenant_id, starts_on)` and `unique (tenant_id, ends_on)`; the `period_chain_broken` check | strong plus detective |
| One invoice per boundary | `unique (tenant_id, boundary_on)`; insert `on conflict do nothing` | strong |
| At most one cut per period, only to its own mark, only on the tail | the periods trigger; `cut_reason` set once | strong |
| A staff movement applies once, after the frozen number of other staff approved it | `approvals.state` under the row lock; `approval_votes` primary key; the requester refused | strong |
| Money is applied only from an active receipt to an invoice of the receipt's own tenant | `allocation_add`'s check under the receipt lock; a deferred constraint trigger on allocations; the receipt guard refuses a tenant change while allocated; `allocation_misplaced` (SEC-28) | strong plus detective |
| One pending request per receipt, invoice or rule | `unique (subject) where state = 'pending'` on approvals; `movement_open` refuses a pending subject before it applies anything at once, under the subject's row lock (adapters' item 29) | strong |
| Money that did not apply never goes through on one person's word | `movement_open`, over the run since the subject last applied an action that ends runs: a rejected request's requester is refused, and any reject, withdrawal or stale end makes every request wait for another approver (SEC-31, SEC-32). A refund leaves the receipt held, so it never ends the run; `approval_actions.ends_run` says which actions do, fixed by N2's trigger (SEC-33) | strong plus test |
| An approval never applies against state that moved after the request | each `_apply` re-checks under its own locks and ends the request `stale` instead (5.7) | aggregate plus test |
| A delayed lowering never undoes a later raise | the rule in force is the newest written (`set_at`) among those begun | strong |
| A vehicle pays for a period at most once | `unique (vehicle_id, period_id)` on lines | strong |
| An issued invoice never changes its lines or amounts | triggers on lines and invoices; only procedures write | strong |
| Paid plus credited never exceeds the total | check constraint | strong |
| `paid_cents` equals the sum of allocations | same transaction; `billing.job_invariants` | strong plus detective |
| One M-Pesa TransID is a fare or an invoice payment, never both | `payments.payments.trans_id` unique (section 5.1) | strong |
| A receipt is applied and refunded at most up to its amount, pending refunds included | `allocated_cents + refunded_cents <= amount_cents` by check, both moved with their rows; the invariant job | strong plus detective |
| Rada's shortcode is never a vehicle's payment target | `fleet.vehicle_set_payment_target` checks `core.collection_shortcodes`; adding a shortcode refuses one ever used as a target | strong (both doors) |
| Only staff change packages, terms, prices and credits | grants to `rada_api`; `identity.assert_staff` in each; pgTAP refuses an owner | strong |
| A period's figures are those at its start, whenever the run happens | Links cannot be backdated: `fleet.link_device` refuses a past start, and an unlink closes at `now()`. Package terms, tenant prices and subscriptions are keyed by `from_at`, never earlier than `now()` when written. The tenant's status is read as at `b` from `tenancy.tenant_status_log` (BW-3) | strong |
| One bad row never stops a run | each row in its own subtransaction, set aside with its code and retried with backoff; counted in `job_invariants` (BW-1) | strong plus detective |
| Every enforcement step happens, at any scale | `accounts.next_action_at` selected in order with `skip locked`; an overdue action is a `job_invariants` check (BW-4) | strong plus detective |
| A Basic or overdue tenant still records positions, trips and fares | `feature_enabled` is never called on those paths; a pgTAP and a source test pin the call sites (section 8) | strong plus test |

## 3. Money rules

### 3.1 Who is billed for a period (Q2, C3)

For tenant T, the next period starts at `b = billing.day_start(accounts.next_starts_on)`. All of it is computed
at the next run after `b` from history, so a run a day late gives the same lines.
- **No invoice** when `tenancy.status_at(T, b)` is not `active` (Q16): the period is skipped (section 3.4). The
  status is read as at `b`, never at the run (BW-3).
- **The terms, fixed at `b`.** One function, `billing.period_terms(p_tenant, p_b)`, gives them:
  - the package: the newest `subscriptions.from_at <= b`, otherwise `basic`;
  - `period_days` and `due_days`: the package's newest `package_terms.from_at <= b`;
  - the unit price: the tenant's newest `tenant_prices.from_at <= b` for that package, otherwise the terms' price.
  - They are stored on the period row, so nothing later reads them again.
- **Advance lines, for the new period:** each vehicle of T with a device link open at `b` (`effective_from <= b`
  and (`effective_to` is null or `effective_to > b`)). One line per vehicle, at the period's unit price. A device
  swap, which closes the old link at the instant the new one opens, is one vehicle.
- **Arrears lines, for the previous period Q (C3).** Q is the period that ends at `b`. Its last block is
  `[block_from, b)`, which is the whole of Q when Q has no marks (3.6). A vehicle of T is billed for Q when all four
  hold:
  - Q is `billable`, and the vehicle has no line for Q yet;
  - the vehicle had no link at the block's start;
  - it was linked at some instant `s` inside the block;
  - it was not new. **"New" is judged per block** (SEC-06, SEC-23), at the vehicle's first link inside the block
    (`s0`). The vehicle is not new when a link of T for the same vehicle, the same plate (`fleet.plate_norm`) or
    the same device overlaps `[s0 - new_lookback_days, block start)`.
    - Links before the block count, those in Q's earlier blocks included.
    - Links inside the block never make it not new, so a swap or a relink during installation keeps its first
      block free.
    - So a vehicle is new for the rest of one block at most, however it is unlinked and relinked over the marks.

  The arrears line is priced from the block's start by 3.6's formula, at Q's frozen unit price. For a Q with no
  marks that is the whole unit price. A new plate on a new device stays free until the next period (Q2). Unlinking at 23:59 and relinking at 00:01 gives an arrears line on the next invoice, and so does
  moving the device to a newly created vehicle.
- A vehicle sold or retired mid-period keeps the line it was billed on (no refunds, Q2).
- One function computes the lines: `billing.lines_for(p_tenant, p_b)`. The run, `preview_next` and the tests all
  call it (DRY), so a different answer to C3 changes only that function.

### 3.2 Amounts (C1, Q8)

- KES in integer cents, `bigint` on totals, at most 10,000,000 per line.
- `total_cents` is the sum of the lines. The price is what the tenant pays: no VAT is computed or shown (Q8), and
  the statement says so.
- `due_on` is `starts_on + due_days`, from the period row: fixed at `b`, whenever the run happens. A late run
  never moves the due date; staff can extend it.

### 3.3 Trial and the first period (Q1, Q14)

- The trial starts on `d0`, the Nairobi date of the tenant's first device link ever (the earliest
  `fleet.vehicle_devices.effective_from` of T).
- **Billing's start (PM-1).** No account opens while `billing_from` is null or still ahead. Once it has passed,
  the trial starts on `t0`, the later of `d0` and `day_of(billing_from)`. That is Q18's recommendation, a fresh
  trial for every tenant already tracking. If the user answers no, `t0` is `d0`, and the first anchor is the later
  of the trial's end and `day_of(billing_from)`. Either way, no period starts before billing does.
- The issue job opens the account at most 15 minutes after the later of that first link and `billing_from`
  (section 6.1), with a `trial` period `[t0, t0 + trial_days)`. `next_starts_on` is the trial's end, the tenant's
  first anchor.
- With `trial_days` 0 there is no trial row, and the first period starts at the next midnight.
- Once per tenant: the account row is never deleted, so unlinking everything and starting again never restarts
  the trial.
- During the trial, the features are those of the newest subscription, or Standard's if there is none (Q14). A
  package chosen during the trial is billed from the first period.

### 3.4 Skips and the return (Q16)

- **When T is not active at `b`,** the run writes a `skipped` row from `b`. It runs to the first later midnight `m`
  at which `status_at(T, m)` is `active`. If there is none yet, it runs through the last day the run may decide.
  - One pick decides a skip of any length, so catch-up never takes a day per pass.
  - While the skip lasts, a later pick extends the same row's `ends_on`.
- **The next period starts at `m`, a new anchor.** The suspended days are never invoiced. The day of reactivation
  is free, which is less than a day.
- **What a skip costs Rada.** Arrears for the period before a skip are not billed, because arrears only reach
  back one period. Suspension is a staff decision, so a tenant cannot use this to avoid paying, and
  `skip_short_2d` shows a short skip that crossed a start (security's Low).

### 3.5 Edits and short periods (app's points (a) and (b))

- **An edit applies from each tenant's next period.** Package terms, tenant prices and subscriptions are keyed by
  `from_at`, never earlier than `now()`, and a period reads them as at its own start. A running period therefore
  never changes, and each tenant meets the edit at its own next start. Staff may also set a later `from_at`, to
  schedule a change.
- **A changed period length** applies the same way. A tenant's periods have no fixed rhythm: each starts where
  the last ended, with the length in force then.
- **There is no floor on the period.** What keeps a short period workable:
  - `due_days <= period_days`, by check, so an invoice is due by the end of its own period;
  - at issue, reminder steps that fall on or before the issue day are marked sent, so the issue SMS is never
    followed at once by "due soon";
  - reminders follow one invoice per account, the open one with the earliest due date (6.3). So ten open
    invoices never mean ten reminders a day;
  - the pause still follows each invoice.
- **What a daily period costs.** A daily period means a daily issue SMS. That is the staff's choice in the panel,
  which should show the period next to the price.
- **Long periods (PM-2, Q19)** have their own rules in 3.6.

### 3.6 Marks inside long periods (Q19; L1, L2, L3, L5; SEC-16)

- **The marks.** Each billable period freezes `mark_days` (from `billing.settings`, 30, 7 to 31) beside
  `period_days`. Its marks fall at `starts_on + k * mark_days` for k >= 1, while `(k + 1) * mark_days <=
  period_days`. The last stretch is never shorter than a mark, so a period of up to 59 days (at 30) has no mark,
  and monthly tenants keep the rules above exactly.
- **Blocks.** A billable period's blocks run between its boundaries that decided: its start, each mark at which
  the tenant was active, and its end. `accounts.block_from` holds the start of the tail period's current block. A
  mark passed while the tenant is not active decides nothing, so the block runs on across it to the next mark that
  decides. A suspension over a mark therefore drops no addition (SEC-27).
- **The next boundary.** `accounts.next_mark_on` is the tail billable period's next mark, or null when it has none
  left or the tail is not billable. The issue job's boundary is `coalesce(next_mark_on, next_starts_on)`, indexed
  by expression. One boundary is decided per pick, in its own subtransaction, from that day's 00:00 plus
  `issue_settle`, as a period start is.
- **At a mark `c` of the tail billable period `p`,** with the tenant active at `c` (`status_at`; otherwise the mark
  decides nothing: only `next_mark_on` moves, and `block_from` stays), in this order:
  1. **The upgrade cut (L2; PM-6, SEC-41).** If `billing.cut_due(tenant, c)` holds (the one predicate, which
     `lines_for` and the run both call). That needs the newest subscription by `c`'s 00:00 to meet all of these:
     - it was promised as an upgrade: `kind = 'upgrade'`;
     - its `applies_on` is at or before `c`, and after `p`'s start;
     - `billing.is_upgrade(tenant, p, package, c)` still holds at the mark: a strictly higher `rank` than `p`'s
       package, and a daily price for the tenant at `c` (through `billing.terms_for`, which prices the period the
       cut opens, tenant prices included) at least `p`'s frozen one, cross-multiplied in bigint.

     Terms or a tenant price lowered after the choice make the cut wait for the next start, in the tenant's
     favour, never as a credit. A choice held over a mark the tenant was not active at cuts at the next mark that
     decides. When it does:
     - `p.ends_on` becomes `c`, `cut_reason = 'upgrade'`, and `next_starts_on` becomes `c`;
     - each invoice with lines for `p` gets a system credit note (`created_by` null, reason `period_cut`) of the
       sum over its lines for `p` of `floor(amount * (old_end - c) / (to_on - from_on))`, capped at total minus
       credited. Rounded in Rada's favour (SEC-16);
     - the next pick decides the new period at `c`, on the new package, at its full length, and the credit applies
       to its invoice at issue. After a cut `p` is no longer the tail, so a second cut is impossible: an
       up-down-up cycle credits once.
  2. **Otherwise, additions (L1)** for vehicles with no line for `p` yet:
     - a vehicle first linked inside the block ending at `c` (`[block_from, c)`), with no link at its start, and
       not new (3.1's rule, judged per block), pays from `block_from`. This closes "unlink over the start" within
       one block (SEC-16), and unlinking over every mark too (SEC-23);
     - then a vehicle with a link open at `c` pays from `c`;
     - the amount is `round(unit * (p.ends_on - from_on) / period_days)`, half up, at `p`'s frozen price.
  3. **An invoice** for those lines, keyed `unique (tenant_id, boundary_on)`, due `c + least(p.due_days, 31)`.
  4. `block_from` becomes `c`.
- **A period start after marks.** C3's arrears look back to the previous period's last block, `[block_from, b)`,
  priced from its start by the same formula (3.1). For a period with no marks the block is the whole period, so C3
  is unchanged. After an upgrade cut the last block ends at the cut, so the new period's invoice carries it. "New"
  is judged per block (SEC-23) and keeps `new_lookback_days` (60). A vehicle is new for the rest of one block at
  most, so security's `greatest(lookback, period_days)` is not needed.
- **A downgrade never cuts (L3):** it applies from the next period. **No automatic refund on closing or
  suspension (L4):** a skip starts at the next period start, and finance credits by hand under 5.7.
- **The choice is frozen (PM-6, PM-7, SEC-41 (1) and (2)).** `billing.subscriptions` stores `kind` (`upgrade` or
  `other`) and `applies_on` (never before `from_at`'s day), with no defaults. Both come from one
  `billing.change_applies_on(tenant, package, at)`, and `subscription_change` writes them:
  - RD409 `boundary_pending` while the account's next boundary is at or before today and still undecided (from its
    00:00 until the pick). The account row is then exactly current whenever a promise is made, so no promise
    comes from a stale boundary, catch-up after `JOBS_OFF` included. The cost is about 20 minutes on that tenant's
    boundary days, plus incidents, when refusing fails closed;
  - no billable period now (a trial, a skip, or before the first period): `('other', today)`, because the features
    follow the choice at once and the next start bills it;
  - `next_mark_on` set and `is_upgrade(tenant, tail, package, next_mark_on)`: `('upgrade', next_mark_on)`. A
    rank-99 package at KSh 0, or a tenant price below the tail's, is `other` from the start;
  - otherwise `('other', next_starts_on)`. If the tenant is not active at that start, the period is skipped, and
    the return bills the newest choice.
- **`rank` is fixed after insert:** the package guard refuses a change, RD403 `billing_immutable`. Display order is
  its own column, `sort_order` (1 to 999, not unique, ties by code). The seed ranks and sort orders are 10, 20 and
  30. A rank edit after a choice therefore cannot turn a pending downgrade into a cut. `package_terms_set` stays
  solo, and `terms_lowered_7d` shows it (SEC-41 (4), the user's decision).
- **What the panel says.** `subscription_change` returns the row's `applies_on`, and `account_get` reads the stored
  one. Price and terms edits still apply from the next period, and an addition pays the running period's frozen
  price.

## 4. Time (D1, D4)

- **Days.** `billing.day_start(p_day date) returns timestamptz` (00:00 Africa/Nairobi) and `billing.day_of(p_at
  timestamptz) returns date`. Both are immutable, and every rule here calls them.
  - A period is `[day_start(starts_on), day_start(ends_on))`. 23:59:59.999999 on its last day is inside it, and
    00:00:00 on `ends_on` is in the next.
- **One period function (D1).** `billing.period_at(p_tenant, p_at timestamptz) returns table(period_id, kind,
  starts_on, ends_on)` gives the decided period holding `day_of(p_at)`, or no row when none is decided yet. The
  run, the reads and the tests call it.
- **"Today" for reminders** is `day_of(p_as_of)` (L5), so a test at a past instant means what it says. A step,
  and the pause, fall due at `reminder_at` on their day (L3).
- **Money time (D1): M-Pesa's `TransTime` counts**, as it does for fares.
  - A payment stamped 23:59:59 on its due date that arrives at 00:10 is on time.
  - The arrival time is kept as evidence.
  - A `TransTime` more than 7 days from arrival is held (`time_out_of_bound`), never applied.
- **The clock day (PM-1).** An invoice's `clock_on` is the later of `due_on` and `day_of(issued_at)`. Its overdue
  steps and its pause count from `clock_on`, not from `due_on`. An invoice issued late, after an outage, `JOBS_OFF`
  or a catch-up, therefore never pauses an owner who had no time to pay it. `due_on` stays as issued, and the
  statement shows it.
- **The overdue drop waits for Rada's own money, and only for it (BW-2, SEC-04).** An invoice's pause instant is
  `reminder_at` on day `clock_on + pause_after_days`. Under the account lock, the pause applies only when both hold:
  - the instant is at least 30 minutes past;
  - the pipeline has caught up past the instant. That means three things:
    - no `payments.inbox` row with `source = 'daraja_billing'`, received before the instant, is still `new` or
      `parsed`;
    - every `collection` payment with `trans_time` before the instant has a receipt. A payment with no receipt
      yet, a set-aside one included, cannot say whose it is, so it holds every pause platform-wide (security's
      confirmation; `pause_blocked_1h` shows it);
    - none of this tenant's receipts from before the instant is `unverified` or `pending`. A receipt that names
      its tenant holds only that tenant's pause. So a receipt waiting up to 48 hours for Pull never holds anyone
      else's.

    This covers the receipt job being behind, off under `JOBS_OFF`, or setting rows aside.

  **The promise, restated honestly (SEC-04).** A payment Rada has received before the pause instant is always
  applied first. A confirmation Safaricom delivers later lifts the pause on arrival.

  A stuck fare row blocks nothing. A collection row from the fare URL becomes a held `wrong_door` receipt, which
  could never lift a pause, so it need not block one.
  - A pause that is due but blocked by intake for more than an hour is a `job_invariants` check, so a block is
    never silent.
  - A held `reference_invalid` receipt does not block pauses either: it cannot say whose it is, and letting it
    block would be the platform-wide shape again. Instead, a receipt held for more than one day is a check, and
    the paused owner's SMS tells them to call.
- **The run never reads the clock for the figures (D4).** The job finds which periods are due from `p_as_of`,
  which defaults to `now()` and is refused when later than `now()`. A test can run at a past instant, but nothing
  can bill early. The figures depend only on `b` (section 3.1).
- **A period is decided only from `b + issue_settle` (15 minutes, SEC-05).** `now()` is a transaction's start, so
  a link, subscription or terms change begun at 23:59:59 can commit after 00:00 and still be "at `b`". The settle
  window is above the 60 s statement timeout and the 5-minute idle-in-transaction timeout. The `link_unbilled`
  check (section 6.4) counts any vehicle with a link open at `b` and no line for a billable period.

## 5. Money in

### 5.1 Intake: one list of Rada's shortcodes, checked at every door (A1, A2, A5)

Safaricom sets `BusinessShortCode` in the body, so it decides; the URL path is the second line.
- **`payments.payments.state` gains `collection`:** money into one of Rada's shortcodes. Such a row has no tenant,
  vehicle or trip (check constraint).
  - Every fare read already filters by named states (`matched`, `assigned`, `pending`, `unmatched`), so a
    collection row never appears in a hesabu, an unmatched list or a match.
  - `payments.trans_id` stays unique across both, which gives A5 by constraint.
- **`payments.inbox.source` gains `daraja_billing`,** for the billing confirmation URL that app mounts later, with
  its own path secret (A2, adapters' design).
- **`payments.job_process_inbox`:**
  - It routes a row whose shortcode is in `core.collection_shortcodes` to state `collection`, before any fare
    matching.
  - A `daraja_billing` row whose shortcode is not in the list becomes inbox `mismatch` (`not_a_collection_shortcode`)
    and never a receipt (A2: the money did not reach Rada).
    - The likeliest cause is Rada's own new number registered before it was listed. So
      `core.collection_shortcode_add` sends that shortcode's `mismatch` rows back to `parsed`, in its own transaction,
      to be routed again (adapters' R3).
    - The evidence row itself is never rewritten; only its status changes, as the inbox's trigger allows.
  - A collection row from the fare URL is still Rada's money. It becomes a held receipt (`wrong_door`), never
    applied by itself.
  - The amount and time bounds hold as for fares. Out-of-bound collection money is held, not rejected, because it
    is in Rada's paybill.
- **`fleet.vehicle_set_payment_target`** refuses a listed shortcode with RD409 `shortcode_reserved` (A1).
  - `core.collection_shortcode_add` refuses a shortcode that any vehicle target, open or closed, has ever used
    (RD409 `shortcode_in_use`). So the two can never overlap, whichever was written first.
- **`payments.assign_unmatched`** needs no change: it takes only `unmatched`. A pgTAP case pins that a collection
  row is refused.
- **`payments.mark_reversed`** accepts a `collection` row (section 5.5).
- **Only a paybill may be advertised (adapters' R1, N3).** A till confirmation carries no account reference, so every
  till payment would be held `reference_invalid`.
  - `advertised` is allowed on `kind = 'paybill'` only (check constraint).
  - At most one row is advertised (partial unique index), so `paybill` in an SMS is never ambiguous.

### 5.2 From payment to receipt, and verification (SEC-03, V)

`billing.job_apply_receipts` (section 6.2) turns each `collection` payment that has no receipt into one:
- `account_ref` is read once: trim it, then require exactly 6 ASCII digits (`^[0-9]{6}$`). Nothing is stripped to
  make a number, so text with a control, bidi or zero-width character is never read as an account (SEC-29). It
  must pass the Damm check and name an account.
  - Otherwise the receipt is held as `reference_invalid`, with no tenant. It is never matched by nearness.
  - A typo fails the check digit, so it cannot land on another tenant's account.
- `wrong_door` and `time_out_of_bound` are held as such.
- Anything else is `unverified` for the account's tenant while `verify_mpesa` is on. With it off, the receipt is
  `active` at once, with `verified_by = 'off'`.

**Why verify.** The confirmation body is believed only as far as the origin check (path secret, Safaricom's IP
list, Caddy's forwarded address). A forger who gets past that also knows the TransID they made up, so a check
keyed by TransID alone verifies nothing. The evidence must come back on Rada's own authenticated call to
Safaricom.

**Path P, Pull Transactions (the user's choice, V).**
- **What it is.** Safaricom's Pull API returns the paybill's transactions for a time range, in the response to
  Rada's own TLS call. Adapters' notes are under their SEC-03 heading in `requests-to-db.md`.
  - It is registered once per shortcode, with the organisation's nominated number, and production needs
    Safaricom's approval.
  - It reaches back 48 hours, and it has no status field.
- **The worker's loop** (`Every(300)`):
  - read `billing.pull_window(p_as_of)`: per listed paybill (or one retired less than 48 hours ago), from the
    earlier of the oldest in-flight M-Pesa receipt's `paid_at` less 5 minutes and the paybill's pulled-through mark
    less 10 minutes, never more than 47 h 50 m back, to `p_as_of`. No rows while `verify_mpesa` is off;
  - pull the range page by page, through adapters' `pull(shortcode, start, end)`;
  - store each page with `billing.statement_record(p_shortcode, p_lines)`, as `rada_worker`. `p_lines` is a JSON
    array of at most 1,000 `{trans_id, amount_cents, trx_at, bill_ref, kind}`, otherwise RD400 `lines_invalid`. A
    line seen before is skipped. One that disagrees with the stored line sets `conflict_at` and is counted, and it
    never overwrites. Each line still without its collection payment takes it once the payment exists. It returns
    `(stored, seen, conflicting)`;
  - once every page of the range is stored, mark it with `billing.statement_pulled(p_shortcode, p_through)`. The
    mark only moves forward, so a pull that failed part way leaves no gap;
  - then run `billing.job_verify_receipts` (6.6).
- **The match.** An `unverified` receipt becomes `active` (`verified_by = 'pull'`) when a paying line
  (`billing.statement_pays`) has the same TransID, shortcode, amount and account text (`billing.account_text` on
  both sides).
  - A paying line that differs in any of them, or a line in conflict, holds it as `unverified_failed`. A line of
    another type decides nothing. With no deciding line 48 hours after its `paid_at`, it is held too (why
    `not_a_payment` when a line of another type exists, otherwise `no_line`). `receipt_unverified_1h` fires long
    before then, so a worker outage shows well before receipts fail.
  - The receipt keeps why on `unverified_why` (`mismatch`, `reference`, `conflict`, `not_a_payment` or
    `no_line`), and the why never changes.
  - An account text that names another account raises a security alert, never with the payer's text:
    `payment_reference_mismatch` (high) for a confirmation, `collection_reference_mismatch` (medium, with the
    recorder) for a staff entry.
  - A line decided this way takes its receipt's payment, so it leaves `statement_lines_unmatched`.
- **Staff verification.** Staff can verify a held `no_line` or `reference` receipt from the statement finance
  read, with `billing.receipt_verify`, and it always waits for a second trusted person: the action's floor,
  `billing.approval_actions.min_needed` 1, holds whatever its rule.
  - Staff never choose the tenant. A `no_line` receipt stays with the tenant it was paid to. A `reference` receipt
    goes to the account its statement line's text names (`billing.account_named`, the receipt's own rule).
  - A `no_line` receipt whose line has been stored since, or a `reference` receipt whose line is in conflict, is
    refused. It leaves only by refund.
  - Verified, it is `active` with `verified_by = 'staff'`.
- **What else it gives.** The same lines are the statement side of the daily reconciliation (5.9), so finance
  checks a report instead of the portal. A line with no `collection` payment means a confirmation that never
  arrived: the check `statement_unmatched_1h` counts these, and finance records the payment by hand.

**Path S, Transaction Status (the reversal watch, and the fallback if Pull is refused).**
- `status()` returns only `pending` and a `query_ref` (the ConversationID, assigned by M-Pesa). The answer arrives
  later, on app's result route, so this path waits for integration.
- **Query (worker):** `billing.receipts_to_query(p_limit)` returns the receipts due a query: none in flight, with
  backoff by try. The worker calls `status()` for each and records `billing.receipt_query_sent(p_receipt,
  p_query_ref)`, which counts a try.
- **Result (app's route, later):** the body is stored in `payments.status_results` (0017), keyed by `trans_id`
  and `conversation_id`.
- **Apply (worker):** a reader of unused results and a mark, then `parse_status_result`, then
  `billing.receipt_status_apply(p_query_ref, p_trans_id, p_state, p_amount_cents)`.
  - It refuses a `query_ref` that is not an open query for that TransID. This is the forgery guard: the
    ConversationID travels only in Rada's own TLS response.
  - `unknown` and a timeout body are failed tries. After `N` failed tries the receipt is `unverified_failed`.
- **The reversal watch** re-queries `active` M-Pesa receipts at +1 and +7 days (the window is security's call). A
  `reversed` answer marks the payment, and the receipt job unwinds it (5.5).

**Until one path exists, no real tenant money is taken** (security's verdict). For the sandbox, `verify_mpesa` is
off, and the daily reconciliation (5.9) covers the receipts. Path P lands in 0036 (the user chose it, V). Path
S's query and apply halves can be built and tested now, against stored rows, but are not scheduled without the
route.

### 5.3 Applying money (C5, D3)

- An `active` receipt's free amount goes to the tenant's `open` invoices, oldest boundary first, partly when
  it does not cover one.
- What is left is the tenant's credit. It applies to the next invoice at issue, in the issue transaction.
- An invoice whose `credited_cents + paid_cents` reaches its total becomes `paid`.
- **Lock order, everywhere:** an approval row first when there is one (5.7), then the account row (`for update`),
  then its invoices in period order, then the receipts
  in id order.
  - The receipt job alone takes one more lock, first: it claims its `collection` payment rows `for update skip
    locked` before any account (L2). Two workers therefore never pick the same payment, and never wait on the
    unique `payment_id` while each holds an account the other needs. No path locks an account and then a payment
    row.
  - The issue run, the receipt job, the verify job, the reminders job and every staff money procedure take the
    account row first. So per tenant they serialise and cannot deadlock.
  - A path that needs two accounts (reassignment, SEC-07) locks both in `tenant_id` order before anything else.
  - A payment arriving while its invoice is being issued waits on the account row and applies after.
- One internal procedure does all of this: `billing.account_settle(p_tenant)`.
  - It applies each `active` receipt's free amount (`amount_cents - allocated_cents - refunded_cents`, so a pending
    refund stays reserved, SEC-24) to the open invoices, oldest `boundary_on` first. It sets `paid`, and lifts the
    overdue pause when no open invoice is past its grace.
  - Every money path calls it, so the account owns its own transitions (Tell-Don't-Ask).
- **One place moves the counters: `billing.allocation_add(p_receipt, p_invoice, p_tenant, p_amount_cents,
  p_reason)`** (internal, db's; adapters' proposal). It inserts one allocation, positive or negative. In the same
  statements it moves the invoice's `paid_cents` and `status` (`open` or `paid`) and the receipt's
  `allocated_cents`. The checks on both tables refuse an overdraw.
  - **It ties the allocation to its receipt (SEC-28).** It reads the receipt under the caller's lock and raises
    RD409 `receipt_state` unless the receipt is `active` and its tenant is `p_tenant`, the invoice's. The database
    keeps two backstops, in adapters' block, for any later path that writes round it:
    - the receipt guard refuses a tenant change while `allocated_cents > 0`, so a reassignment releases first;
    - a deferred constraint trigger refuses, at commit, a positive allocation whose receipt is not `active` or
      belongs to another tenant (RD403 `billing_immutable`). It costs one primary-key read per allocation.
    - The check `allocation_misplaced` (6.4) shows anything that got past both.
  - It has no exception handler (L7) and takes no lock. The caller holds the account, the invoice and the receipt
    in the order above.
  - Its callers: `account_settle` (`settle`), db's `credit_release` (negative, `credit_release`), and adapters'
    `receipt_release` (negative, `reversal` or `reassign`). `receipt_release` walks the receipt's net allocations
    per invoice, newest first.
  - It recomputes nothing else. The caller then calls `account_settle`, which recomputes `next_action_at` and the
    pause.

### 5.4 Cash and bank (Q9)

`billing.receipt_record(p_actor, p_tenant, p_method, p_reference, p_amount_cents, p_paid_on, p_note)`, finance
(`customer_billing_edit`):
- `method` is `cash` or `bank`; a repeat `(method, reference)` is RD409 `receipt_exists`;
- written `pending`, then made `active` at once when the approval rule allows it, otherwise on approval (5.7);
- audited;
- settles the account.

### 5.5 Reversal (A5)

- **Until the reversal watch exists (5.2, path S), `payments.mark_reversed` is a staff call.** Nothing watches
  reversals automatically yet. Pull cannot see them.
- When a collection payment is marked `reversed`, the receipt job unwinds the receipt in one transaction:
  - `receipt_release(p_receipt, 'reversal')`: a negative allocation for each it had, through `allocation_add`, so
    its invoices go back to `open`;
  - receipt `reversed`;
  - settle the account.
- A request pending on the receipt is left alone. Its `_apply` finds the receipt reversed and ends it `stale`
  (5.7), so no job path ever locks an approval row.
- The pause can return on the next reminders pass.
- Audited, with an event.

### 5.6 Refunds and misdirected money (A3)

A fare paid into Rada's paybill stays a held receipt and is never credited to a tenant or a trip. The reference
cannot prove the vehicle, and "that was my passenger's fare" is the abuse it would invite.
- Finance reverses it to the payer in the M-Pesa portal within 7 days of `paid_at` (A3). The `receipt_held_1d`
  check leaves six of those days. STK and the reversal API are later.
- Rada bears Safaricom's charge (A3), so the refund is the full amount received. The charge is Rada's cost and is
  not booked in billing.
- Finance then records it with `billing.refund_record(p_actor, p_receipt, p_amount_cents, p_mpesa_reference)`: a
  row in `billing.refunds`, audited, under the approval rule (SEC-08).
- A refund may be partial. What is left stays the tenant's credit.
- It never exceeds the receipt's free amount, so allocations plus refunds stay within the amount. A pending refund
  is reserved from the moment it is recorded: it adds to `refunded_cents` at once, and a reject or a stale end gives
  it back (SEC-24). So `account_settle` cannot spend money that is waiting to be refunded.
- An overpaid tenant's credit is refunded the same way.

### 5.7 The approval engine for staff actions (SEC-02, Q15, Q15b; SEC-14, SEC-15, SEC-19, SEC-22 to SEC-26)

The user's rule (Q15b): no action is hard-coded as needing approval or not. One engine, with rules as data, set by
Rada's staff admin. It lives in schema `billing` because every action today is billing's. It moves to `core` when a
non-billing action registers, with no dynamic SQL; ADR-0035 says so.

- **The actions** are the rows of `billing.approval_actions`: `credit_note`, `receipt_record`, `collection_record`,
  `receipt_assign`, `receipt_reassign`, `refund` and `approval_rule`. Each names its `permission`, which the
  requester and every decider hold, and `ends_run`, whether applying it ends its subject's run (below). Adding one
  is a seed row, which must choose both, a branch in the dispatch and its `_apply` procedure.
  A pgTAP case checks that every registered action has a branch.
- **The rule in force** for an action at `t` is the `approval_rules` row with the newest `set_at` among those with
  `from_at <= t` (SEC-25). So a row scheduled for later never undoes one written after it: a raise applied today
  outlives a lowering approved last week to start next week.
  - `approvals_needed` counts other staff; the requester never counts (SEC-14).
  - `above_cents` is the day bound, and it applies only to an action that moves money (SEC-22). The sum is the
    requester's movements for this action and this tenant on this Nairobi day, applied or pending, this one
    included, so splitting gains nothing. A null tenant (a held receipt) is its own bucket, matched with `is not
    distinct from`.
  - The movement applies at once when `approvals_needed` is 0, or when the action moves money and the sum is at
    or below `above_cents`. An action that moves no money (`approval_rule`) always needs its `approvals_needed`.
  - Otherwise the typed row waits as `pending` with a `billing.approvals` row whose `needed` is frozen at request,
    so a later rule change never releases or strands it (SEC-14).
- **The seed (SEC-14), starting data only:** `credit_note` 0 (Q15); `receipt_record`, `collection_record`,
  `receipt_assign`, `receipt_reassign` and `refund` 1 above 250,000 cents; `approval_rule` 1 (its `above_cents` is
  0 by check). Every action's `delay` is 1 day (section 1). `ends_run` is false for `refund` and true for the rest
  (SEC-33); it is the action's own, not a rule's, so staff never change it.
- **Request: `billing.movement_open(p_actor uuid, p_action text, p_tenant uuid, p_amount_cents bigint, p_subject
  text, p_ref uuid, p_payload jsonb default '{}') returns uuid`.** Internal, no grant. The action's own procedure
  calls it after its own checks and under its own locks. It returns null to apply now, otherwise the new
  approval's id, which the procedure returns to the panel.
  - `p_subject` names what the request changes: `receipt:<id>` for every receipt action (for a refund, its
    receipt), `invoice:<id>` for a credit note, `rule:<action>` for a rule change. The caller holds the subject's
    row lock: the receipt, the invoice, or the action's `approval_actions` row.
  - **First, a pending subject is refused** (adapters' item 29, security's review section 13). While a request on
    the subject waits, any movement on it is RD409 `approval_state`, even one that would apply at once. A plain
    `exists` is race-free here, because every request on a subject is opened under the subject's lock.
    `unique (subject) where state = 'pending'` is the backstop for requests that wait (SEC-24, D2). So a held
    receipt is never assigned and refunded at once, and a small refund cannot slip in while an assignment waits.
  - **Then, a subject whose last requests did not apply (SEC-31, SEC-32, SEC-33).** It reads the run of requests on
    the subject since its latest `applied` one whose action has `ends_run`, or all of them when none has, by
    `decided_at`.
    - The requester of any `rejected` request in that run is refused, RD403 `same_approver`, on every action on
      that subject, however much later.
    - When any request in the run ended `rejected`, `withdrawn` or `stale`, every request waits, with `needed` at
      least 1, even below the bound or with `approvals_needed` 0. A withdrawal holds a pending entry exactly as a
      reject does, so it must not hand the money a fresh day sum (SEC-32). A stale end counts for the same reason,
      though no path can make a pending entry stale on purpose today.
    - So a cash entry that did not apply never goes active on its recorder's word, and moving it to another
      action's day sum gains nothing.
    - An applied request of an action with `ends_run` ends the run, so a long-lived subject (`rule:<action>`) is
      never barred for ever. Every end sets `decided_at`, a withdrawal and a stale end included.
    - An applied refund does not end it (SEC-33). The receipt stays held, which is the state the run protects, so
      refunding KSh 100 of a rejected entry never unlocks the rest for one person. Only an action that takes the
      subject out of that state ends the run: an assignment, a reassignment, a recording, a credit note or a rule
      change.
    - Deciding is not restricted. The rejected requester may approve someone else's request on the subject, which
      is still two people. A wider bar would strand a held receipt in a finance team of two.
  - `p_payload` carries what apply needs and no typed row holds (7.1 names the keys per action).
  - When the request must wait and fewer active staff than `needed` (as a refused subject raises it) hold the
    action's permission, the requester aside, it is RD409 `approvers_unavailable` at request. A request can then never wait for ever, and the panel
    says why (SEC-26).
  - Accounts count as people only after 72 hours (SEC-42, migration 0038). `identity.staff_trusted` counts a staff
    account in a two-person rule once 72 hours have passed since it was created, its role last changed, it was last
    set active from disabled, or someone else last set its password or TOTP. Each of those restarts raises the
    security alert `staff_trust_reset`. The rule holds in both seats:
    - the approver count above counts only trusted staff;
    - the requester is refused RD403 `staff_untrusted` on every movement, solo or not, so one person's second account
      neither asks for their own approval nor adds a second day sum;
    - the decider is refused the same way in `approval_decide`.
    - The cost: a new account, or one reset by someone else, opens no billing movement for 72 hours, and decides
      none. The go-live runbook creates staff 72 hours before `billing_from`. `approver_actions` stays on
      `identity.staff_has`, so a new account still sees the queue.
  - RD400 `action_unknown`.
- **Decide: `billing.approval_decide(p_actor uuid, p_approval uuid, p_approve boolean, p_reason text, p_version
  integer) returns billing.approval_t`.** Staff holding the action's `permission`.
  - It locks only the approval row, `for update`. Then RD403 `same_approver` for the requester, RD409
    `approval_state` unless `pending` or for a second vote by the same staff member (the votes' primary key), RD409
    `version_conflict` on a stale version.
  - One reject rejects. When the approving votes reach `needed`, the request is decided.
  - On a final decision either way it calls `billing.<action>_apply(p_approval uuid, p_approved boolean) returns
    text` through a CASE on the action. Each `_apply` takes its own locks in 5.3's order: the approval row is
    always first, then accounts in `tenant_id` order, invoices, receipts. No path locks an account and then an
    approval row.
  - **Each `_apply` re-checks, under its locks, what its request checked (SEC-24):** the receipt's state and free
    amount, the target tenant, the invoice's room for credit, the rule's version. When a re-check fails, it undoes
    the request as a reject does and returns the failed check's hint. It never raises for a business reason, so no
    request stays pending because its apply cannot run.
  - The state then becomes `applied` when `_apply` returned null, otherwise `stale`, with `stale_reason`. A reject
    is `rejected`. On a reject, a stale end or a withdrawal: a pending receipt becomes `held` (`approval_rejected`),
    a pending refund `rejected` (its reserve given back), and the rest change nothing.
  - Whatever makes a request stale (a reversal, a settle, a status change) is found at decide. The path that made
    it stale never touches the approval.
  - Adapters write the money-in `_apply` procedures; db writes `credit_note_apply` and `approval_rule_apply`.
  - Audited, with the event `billing.approval_decided`.
- **Withdraw: `billing.approval_withdraw(p_actor uuid, p_approval uuid, p_reason text, p_version integer) returns
  billing.approval_t`.** The requester only (RD403 `not_requester`), while `pending` (RD409 `approval_state`). It
  locks the approval row, calls `_apply(p_approval, false)` and ends the request `withdrawn` (SEC-24). Audited,
  with `billing.approval_decided`.
- **Rule changes: `billing.approval_rule_set(p_actor uuid, p_action text, p_approvals_needed integer,
  p_above_cents bigint, p_delay interval, p_reason text, p_version integer) returns table(id uuid, approval_id
  uuid)`.** Staff `platform_settings`. It is itself the action `approval_rule`, governed by the rule in force for
  `approval_rule`, so nobody lowers a control alone (SEC-15).
  - `p_version` is the action's `version`, as `approval_rules_list` showed it. A stale one is RD409
    `version_conflict` at request, and ends the request `stale` at apply. One change is pending per action, by the
    subject `rule:<action>` (D2).
  - `p_delay` is the new rule's own `delay`: how long a later lowering of it will wait.
  - **A lowering** (any one of fewer approvers, a higher bound or a shorter delay, so a mixed change is a lowering)
    is announced at request: the event
    `billing.approval_rule_lowered`, and `approvals_list` shows it to every `platform_settings` holder. Staff have
    no phone, so there is no SMS. Once approved it takes effect after the `delay` of the rule it lowers, which the
    requester cannot shorten (SEC-26). While one lowering waits to take effect, another lowering of the same action
    is RD409 `approval_state`.
  - **A raise** applies at once, from `now()`. Because the rule in force is the newest written, it also ends a
    lowering still waiting (SEC-25).
  - A count above the active staff holding the action's permission, less the requester, is RD409
    `approvers_unavailable`, so one mistake cannot freeze every movement (SEC-15).
  - Out-of-range numbers, and a non-zero `above_cents` on an action that moves no money, are RD400 `rule_invalid`
    (SEC-22).
  - **A lone holder.** While only one active staff member holds `platform_settings`, the seed's 1 other approver
    cannot be met, and every rule change is `approvers_unavailable`. The way out is a rule row written by a
    reviewed migration, the user's call; the runbook names it (ops).
- **Detective checks for solo movements (SEC-19):** `solo_over_bound_1d` and `solo_over_bound_7d` (6.4) cover
  every action applied with no other approver, credit notes included, against `flag_bound_cents`. They block
  nothing.

### 5.8 Reassigning a receipt (SEC-07)

`billing.receipt_reassign(p_actor, p_receipt, p_tenant, p_reason, p_version)`, finance, under 5.7:
- both account rows are locked in `tenant_id` order;
- negative allocations on the old tenant reopen its invoices;
- the receipt becomes `active` for the new tenant;
- both accounts are settled;
- it is audited on both tenants.

A valid but wrong account (an owner with two companies, a payer copying a friend's SMS) is then fixed without Rada
losing the money.

### 5.9 Daily reconciliation (SEC-03, security's R1)

- **The day is the Nairobi calendar date of `trans_time`, 00:00 to 24:00** (`day_of(paid_at)`), not the 03:00
  operating day, because the portal statement cuts at midnight. The same day is used by the read, the record and
  the check.
- **By TransID, not only by totals.** Comparing count and amount alone lets a forged credit cancel out a missed
  real payment of the same amount. `billing.mpesa_receipts_for_day(p_actor, p_day, p_after_trans_id, p_limit)`
  lists that day's M-Pesa receipts: `trans_id`, `amount_cents`, `trans_time`, the receipt's state, the account and
  `payer_masked`. Keyset on `trans_id`, at most 500 a page.
- Finance compares it with the paybill statement. With path P the statement side is `billing.statement_lines`;
  until then it is the M-Pesa portal.
- `billing.reconciliation_record(p_actor, p_day, p_statement_receipts, p_statement_amount_cents, p_note)` computes
  Rada's side itself, never taking it as input. It returns both sides and the difference.
- The check `mpesa_unreconciled_48h` counts days with receipts and no record after 48 hours.
- The runbook step is security's (`docs/runbooks/billing-runs.md`).

### 5.10 A missed confirmation (security's R3)

- **The gap.** A payment is on the statement, but its C2B confirmation never arrived. It is never credited, and
  its owner is paused once the grace has passed.
- **The staff path.** `billing.collection_record(p_actor, p_shortcode, p_trans_id, p_amount_cents, p_trans_time,
  p_account_ref, p_reason)`, finance, under the approval rule (5.7):
  - it creates the `payments.payments` row itself, `source = 'manual'`, state `collection`, with no inbox row, and
    its receipt in the same transaction, `pending` (adapters' choice 23), so the receipt job never makes a second
    one. Decided, the receipt is what the receipt job would have made of it, for the tenant it was recorded for;
  - a late confirmation of the same TransID is then a duplicate in `job_process_inbox`, never a second credit;
  - when that confirmation's amount or shortcode differs from the entry, the entry was mistyped or false, and Pull
    will fail it. The check `collection_duplicate_mismatch` (6.4) names it within minutes, so finance acts before
    the overdue steps reach a tenant who paid (security's 32(b)). The confirmation itself is kept as the inbox row;
  - while `verify_mpesa` is on, the receipt is `unverified` like any other M-Pesa receipt;
  - the shortcode must be listed, otherwise RD409 `shortcode_unlisted`; a known TransID is RD409 `receipt_exists`;
  - audited.
- **Never `receipt_record`.** Cash and bank receipts are a separate ledger, so a late confirmation would credit the
  owner twice. The runbook forbids it.
- **With path P,** `statement_unmatched_1h` finds these. Whether a statement line may create the payment by itself
  is decided in 0036: it is Rada's own evidence, but it would bypass the approval rule.

## 6. Runs (worker, ADR-0034's `Every`)

All the jobs are `rada_worker` only. Each is one bounded transaction, takes rows with `for update skip locked`
and returns counts, so the worker repeats while a page is full. Each can be stopped with `RADA_WORKER_JOBS_OFF`
without anything being issued twice afterwards.

**One row never stops a page (BW-1).**
- Each account or payment is processed in its own `begin ... exception` block, a subtransaction.
- A row that raises is rolled back alone and set aside with its SQLSTATE and hint. The rest of the page goes on:
  - an account gets a `billing.account_errors` row for that job, with `retry_at` an hour later, doubling to a day;
  - a payment gets a `billing.intake_errors` row, with the same backoff.
- Set-aside rows are skipped until their retry time, so a poison row never takes a page slot on every pass.
- `job_invariants` counts them.

**Page size and subtransactions (L7).**
- `p_limit` is 1..50 for every job, otherwise RD400 `limit_invalid`.
- Every row writes, so each row's block takes a subxid. Past 64 open subxids in one transaction, PostgreSQL marks
  its snapshot suboverflowed. Every other session's visibility checks then go through `pg_subtrans` until it
  commits.
- A nested `begin ... exception` that writes takes its own subxid. So the procedures the jobs call contain no
  exception handler: `account_settle`, `lines_for`, `alerts.notification_enqueue` and `audit.record` have none
  today. The `account_no` draw retries with `on conflict do nothing` in a loop, not with a handler. Their headers
  say so.
- A pgTAP case runs a full page of 50 and asserts `subxact_overflowed` is false in `pg_stat_get_backend_subxact()`
  (PostgreSQL 16, as on the managed cluster).

### 6.1 `billing.job_issue_invoices(p_limit integer default 50, p_as_of timestamptz default now()) returns table(opened integer, decided integer, issued integer, set_aside integer)`

- `every(900)`, repeat while `opened + decided + set_aside >= p_limit`.
- **Errors:** RD400 `limit_invalid` (1..50) and `as_of_invalid` (later than `now()`).
- **Step 1, open accounts.** Only once `billing_from` is set and at or before `p_as_of` (PM-1). Tenants with a
  device link at or before `p_as_of` and no account, at most `p_limit`.
  - The insert is `on conflict (tenant_id) do nothing`, counting only the rows inserted (L1). Two runs on two
    workers can both see the same tenant without an account, and the loser skips it.
  - `account_no` is random and never sequential (A4): 5 random digits, the first nonzero, and a Damm digit. At most 20 draws, then RD409 `account_no_taken`. Opening has no handler, so that fails the pass, which retries. Security's N10 on capacity: at 85% of the 90,000 numbers, about 1 opening in 25 fails a pass, so widen the number before about 50,000 accounts.
  - It writes the `trial` period and sets `next_starts_on` (section 3.3).
- **Step 2, decide due boundaries.** Accounts whose boundary `coalesce(next_mark_on, next_starts_on)` has `day_start(b) + issue_settle <= p_as_of` (SEC-05), with no `account_errors` row of either job waiting for its `retry_at`. Oldest boundary first, `for update of a skip locked`, at most `p_limit - opened`.
  - When one is due and no paybill is advertised, RD409 `paybill_unset` before any subtransaction. Nothing is issued without a way to pay, and `billing-runs.md` has the step.
  - For each account, one boundary, in its own subtransaction:
  - a skip (3.4), or a `billable` period from `period_terms`. If the package has no terms at `b`, which
    `subscription_change` already refuses, it bills `basic` and writes an audit row, so the chain never stalls
    (PM-3);
  - for a billable one with lines, insert the invoice from `lines_for`, `on conflict (tenant_id, boundary_on) do
    nothing`;
  - mark sent the reminder steps on or before the issue day (3.5). That is the real day, `day_of(now())`, so a late issue sends no stale reminder;
  - apply the tenant's credit (`account_settle`);
  - when the invoice is still open and the account's new boundary is after `day_of(p_as_of)`, enqueue the "issued"
    notice in the same transaction. Marks too. In a catch-up, the older invoices are issued silently and listed in the app, so the owner gets one
    SMS, never a burst (PM-1). Reminders then cover everything due (6.3);
  - audit, and the event `billing.invoice_issued`;
  - move `next_starts_on` to the period's end, `block_from` to its start and `next_mark_on` to its first mark.
  - Catch-up after downtime takes one period per account per pick, oldest first, so every period is still
    decided. A skip of any length is one pick.
  - **Marks (3.6).** The boundary is `coalesce(next_mark_on, next_starts_on)`. A mark is decided the same way, in its
    own subtransaction: the upgrade cut, or the additions and their invoice, then `next_mark_on` moves to the next
    mark or null. A mark that decided moves `block_from` to itself; one passed while the tenant is not active
    leaves it (SEC-27).
- `decided` counts boundaries decided, marks included, so the worker repeats a page full of marks. `issued` counts invoices. The counters move at the end of each account's block, because a plpgsql variable is not rolled back with its subtransaction.
- The invoice number is `RD-<the boundary's year>-<6-digit sequence>`.
- Each boundary writes its audit rows: `billing.account_opened`, `period_skipped`, `period_opened`, `package_fallback`, `mark_passed`, `mark_decided`, `period_cut` and `invoice_issued`.
- The upgrade cut is `billing.cut_due` (3.6). Its credits go through `billing.credit_add(..., 'period_cut', null)`, in invoice id order, over lines with `to_on` after the mark (security's N8, as `cut_credit_mismatch` reads them).
- **L7, proved:** worker's `check_issue_page.sql` decides 50 accounts in one pass. `subxact_count` rises by exactly 50 and is not overflowed, and a callee with its own handler overflows it. It runs on a database where 0034 is already committed, because the types' `do` blocks take 16 subxids in the test's own transaction. No callee of 050 may have an exception handler.

### 6.2 `billing.job_apply_receipts(p_limit integer default 50) returns table(receipted integer, unwound integer, set_aside integer)`

- `every(60)`, so a payment lifts a pause within a minute. Repeat while `receipted + unwound + set_aside >=
  p_limit` (L2).
- **What it takes, first:** the `collection` payments with no receipt and no intake error waiting, plus those now
  `reversed` whose receipt is not, `for update skip locked`, oldest first. It uses an anti-join on the unique
  `payment_id`, and a partial index on `payments.payments(state) where state in ('collection', 'reversed')`.
  - Its cost grows with every collection payment ever made. That is fine to about 100,000 (adapters' 32(a)).
    Revisit at about 50,000, as security advises: a payment state for "receipted", or a queue.
- **Then, per payment, in its own subtransaction:**
  - create the receipt with `on conflict (payment_id) do nothing` (SEC-09). `receipted` counts every receipt
    created, held and unverified ones included. Or unwind the reversed one;
  - settle the account, account row first.

### 6.3 `billing.job_invoice_reminders(p_limit integer default 50, p_as_of timestamptz default now()) returns table(taken integer, reminded integer, paused integer, set_aside integer)`

- `every(1800)`, repeat while `taken >= p_limit`. RD400 `limit_invalid` (1..50) and `as_of_invalid` (later than
  `now()`, SEC-09), as on issue.
- **What it takes (BW-4).** Accounts with `next_action_at <= p_as_of`, in `next_action_at` order, `for update skip
  locked`, then their open invoices in period order. This is notifications' `not_before` pattern: every account
  taken has something to do, so a page past the first is never starved.
- **`next_action_at`** is the earlier of two instants: the next reminder step of the account's reminded invoice,
  and the earliest pause over its open invoices. Each falls at `reminder_at` on its day.
  - `account_settle` recomputes it, and so does every path that moves `reminded_step`, `due_on`, the allocations
    or the pause.
  - It is null when nothing is open.
- Per account, in its own subtransaction.
- **Reminders follow one invoice per account (3.5):** the open invoice with the earliest `due_on`, then the
  oldest. A newer invoice's steps wait until the older one is paid. They then resume from its own
  `reminded_step`, so only the latest step due is sent.
  - The steps are `reminder_days`: those up to 0 relative to `due_on`, those after 0 relative to `clock_on`
    (section 4), due from `reminder_at` Nairobi.
  - Only the latest due step past `reminded_step` is sent, and `reminded_step` jumps to it. After downtime, or a
    due date moved later, the tenant gets one SMS, never a burst.
  - The dedupe key `invoice:<id>:d<offset>` (section 9) is a second guard. `reminded_step` is the truth, because
    `alerts.job_prune` deletes old notices.
- **An extension never restarts the steps (L4).** `reminded_step` only moves forward, so a later `due_on` gets the
  steps still ahead of it, by the new date, and never a second "due soon" or "due today". This is intended: staff
  tell the owner the new date when they extend it.
- **The pause (Q5).** It applies at `reminder_at` on day `clock_on + pause_after_days` (L3, PM-1), when an open invoice
  still has money outstanding and Rada's money has drained (section 4).
  - A pause at midnight would queue its SMS until 06:30, and an owner who paid at 05:00 would then hear "paused"
    after the pause had lifted.
  - It sets `restricted_since` and `restricted_for`, audited, with the event `billing.features_paused` and one
    SMS (`account:<tenant>:paused:<invoice>`).
  - `account_settle` lifts it the moment nothing is past grace, after a payment, a credit or an extension.
- **A payment against a queued reminder.** The job enqueues under the account lock, so it never enqueues after
  a payment has committed.
  - A reminder queued a moment before the payment can still go out. That is accepted, because the next one will
    not.
  - `alerts.notification_cancel` is not built.

### 6.4 `billing.job_invariants() returns table(check_name text, failing integer)`

- Run by the worker as a gauge, like `payments.job_invariants`. Ops alerts on it (alerts 46 to 48). It writes
  nothing, so the runbook can call it by hand as the worker.
- **Checks**, a fixed set, because the name is a metric label (`rada_billing_invariant_failing{check}`, L6). The
  names are worker's constant and appear in ops' alert rules, so a rename goes to both in one batch:
  - `undecided_after_0600`: a period whose start day has reached 06:00 Nairobi and is still undecided. Every
    period starts at a Nairobi midnight, so the name still fits. With per-tenant periods it is usually one
    set-aside tenant, so it notifies rather than pages (ops). "Behind" is non-zero for up to 15 minutes after every
    midnight by design, so it is not a check;
  - `period_chain_broken`: a tenant whose periods leave a gap or overlap, or whose `next_starts_on` is not its
    last period's end;
  - `paid_mismatch`: an invoice's `paid_cents` differs from its allocations;
  - `net_mismatch`: an invoice's total differs from its lines (the name is kept from draft 2, where the total had
    a VAT part);
  - `receipt_overallocated`: a receipt allocated beyond its amount, or whose `allocated_cents` or `refunded_cents`
    differs from its rows (pending refunds counted);
  - `allocation_misplaced` (new in draft 5, SEC-28): a receipt with a non-zero net allocation for a tenant other
    than its own, or any non-zero net while it is not `active`, or a (receipt, invoice) pair whose net is negative
    (security's N1: a release written on the wrong invoice);
  - `receipt_held_1d`: a receipt held for more than one day;
  - `collection_unreceipted_5m`: a `collection` payment with no receipt after 5 minutes;
  - `collection_duplicate_mismatch` (new in draft 5's second set, security's 32(b)): a duplicate of a `collection`
    payment whose amount or shortcode differs from it. A duplicate is an `accepted` inbox row with the payment's
    TransID that is not the payment's own row. It counts while the payment's receipt is not usable (none yet,
    `pending`, `unverified` or `held`), and otherwise for 7 days after the duplicate arrived. The usual cause is a
    mistyped `collection_record` (5.10); the other is a forged first confirmation. It is read from the
    `collection` payments, a probe of `inbox_by_trans` each, so it costs what the receipt job's anti-join costs
    (6.2). The amounts are compared as jsonb (`parsed -> 'amount_cents'` against `to_jsonb(amount_cents)`, adapters'
    tested form), so a malformed body cannot fail the check;
  - `set_aside`: `account_errors` rows, plus `intake_errors` rows;
  - `pause_blocked_1h`: a pause due but blocked by intake for more than an hour (BW-2);
  - `action_overdue_1h`: `next_action_at` more than an hour past (BW-4);
  - `link_unbilled`: a vehicle with a link open at the start of a decided billable period and no line for it
    (SEC-05);
  - `receipt_unverified_1h`: an `unverified` receipt older than an hour (SEC-03);
  - `mpesa_unreconciled_48h`: a day with `mpesa` receipts and no reconciliation after 48 hours (SEC-03);
  - `approval_pending_1d`: an approval waiting for more than a day (SEC-02);
  - `solo_over_bound_1d` (draft 4's name for draft 3's `credit_notes_over_bound_1d`): a staff member whose
    movements applied with no other approver, any action, for one tenant on a Nairobi day, sum above
    `flag_bound_cents`;
  - `solo_over_bound_7d` (new, SEC-19): the same over a rolling 7 days, across all tenants, above 4 times
    `flag_bound_cents`;
  - `cut_credit_mismatch` (new): a period cut by an upgrade whose `period_cut` credit notes differ from 3.6's
    formula;
  - `issued_past_due`: an invoice issued in the last 7 days after its own `due_on`. It shows a late run or a
    catch-up (PM-1), which the pause floor has already made safe;
  - `skip_short_2d`: a skip of at most 2 days, ended within the last 7 days, after a billable period. A staff
    suspension just before a start and a return just after drops that period's arrears (3.4); this shows it
    and changes nothing (security's Low);
  - `price_below_terms_7d` and `_1h`: a tenant price set in the window below its package's terms price in force at
    its `from_at`. The user's decision: a price cut stays solo and only shows here;
  - `invoice_extended_7d` and `_1h`: an invoice whose due date staff moved later in the window, read from
    `last_extended_at`, which the invoice guard stamps (index `invoices_extended`). Twice in 7 days counts once.
    The user's decision: `invoice_extend` stays solo and only shows here;
  - `paybill_advertised_7d` and `_1h` (SEC-39): each `core.collection_shortcode_advertised` audit event, an
    advertise or a withdrawal, in the window, written as the change applies (index `audit_log_advertised`). An ask
    has its own event and does not count;
  - `terms_lowered_7d` and `_1h` (SEC-41 (4), the user's decision: alert only): a package's terms set in the window
    whose daily price (price over period days, cross-multiplied in bigint) is below the terms in force just before
    their `from_at`. That is a cut, or the same price over a longer period. A new package's first terms count
    whatever their price, because nothing comes before them. The seed's terms never count;
  - `features_added_7d` and `_1h`: each `billing.package_feature_set` audit event with `"on": true` in the window
    (index `audit_log_feature_added`). An addition applies at once to every tenant on the package. A removal does
    not count, and the seed's keys have no event. The user's decision (2026-10-27): adding a feature stays solo and
    only shows here;
  - the five `_1h` rows exist because an alert is these levers' only control. A 7-day count stays flat when a new
    change lands as an old one leaves its window. Ops pages on `paybill_advertised_1h`, notifies on the other four,
    and shows the `_7d` rows on the dashboard;
  - `statement_unmatched_1h` and `statement_conflict`: with path P, a statement line with no `collection` payment
    after an hour, and a line a later pull disagreed with. Zero until 0036.
- **The 33 names, in worker's order (090 returns them as rows in this order):**
  - `undecided_after_0600`, `period_chain_broken`, `paid_mismatch`, `net_mismatch`, `receipt_overallocated`,
    `allocation_misplaced`;
  - `receipt_held_1d`, `collection_unreceipted_5m`, `collection_duplicate_mismatch`, `set_aside`,
    `pause_blocked_1h`, `action_overdue_1h`, `link_unbilled`;
  - `receipt_unverified_1h`, `mpesa_unreconciled_48h`, `approval_pending_1d`, `solo_over_bound_1d`,
    `solo_over_bound_7d`, `cut_credit_mismatch`, `issued_past_due`, `skip_short_2d`;
  - `price_below_terms_7d`, `price_below_terms_1h`, `invoice_extended_7d`, `invoice_extended_1h`,
    `paybill_advertised_7d`, `paybill_advertised_1h`, `terms_lowered_7d`, `terms_lowered_1h`;
  - `features_added_7d`, `features_added_1h`, `statement_unmatched_1h`, `statement_conflict`.
- **How it runs (worker's `PLANS_invariants.md`, finding 4):**
  - one snapshot under bypass, and each `_7d`/`_1h` pair is one statement (`count(*)` with a 1-hour `filter`);
  - `work_mem` is raised by `set_config` only if a measurement asks for it;
  - no BYPASSRLS owner;
  - narrower windows wait behind a 1 s job-duration alert.
- **Draft 5's third set, sent to worker and ops-and-security by message:** the ten `_7d`/`_1h` names above are new.
  Nothing is renamed. Ops sets their rules as above (rule 47 matches by exclusion), and worker's gauge constant
  takes the 33 names when 0034 lands.
- **Draft 5's second set, sent to worker and ops-and-security in one message:** `collection_duplicate_mismatch` is
  new. It notifies, on rule 47 as ops proposed: the fix is a staff correction, not a broken figure. Nothing is
  renamed.
- **Draft 5, sent to worker and ops-and-security in one message:** `allocation_misplaced` is new. It is a broken
  ledger figure, so it belongs on rule 46's page with `paid_mismatch`. `period_chain_broken` also covers
  `block_from` (outside the tail's start and its next boundary). Nothing is renamed.
- **Draft 4, sent to worker and ops-and-security in one message:** `credit_notes_over_bound_1d` is renamed
  `solo_over_bound_1d`; `solo_over_bound_7d` and `cut_credit_mismatch` are new. `undecided_after_0600` and
  `link_unbilled` also cover marks, and `period_chain_broken` also covers `next_mark_on` (a mark that is not the
  tail's next one).
- **The list for draft 3, sent to worker and ops in one batch.**
  - Nothing from draft 2 is renamed.
  - New: `period_chain_broken`, `credit_notes_over_bound_1d`, `issued_past_due` (worker's PM-1), `skip_short_2d`,
    `statement_unmatched_1h` and `statement_conflict`.
  - These are the names in ops' alerts 46 to 48 and `billing-runs.md`, which win over any other spelling.

### 6.5 The issue SMS

- It is enqueued at issue, just after midnight, and waits out quiet hours until 06:30.
- **Budget.** Billing notices do not take a tenant-cap slot (section 1), and they draw on the platform's notice
  share.
  - Anchors now spread over the month, because each tenant's falls where its trial ended. So issue notices no
    longer pile onto the 1st. At 1,000 tenants on 30-day periods they come to about 35 a day, against the notice
    share of 350.
  - Before that scale, the user sets a billing share or a higher cap. Ops' alert 34 shows it coming.

### 6.6 `billing.job_verify_receipts(p_limit integer default 50, p_as_of timestamptz default now()) returns table(verified integer, failed integer, set_aside integer)` (0036, path P)

- Run by the worker's Pull loop after each pull, and repeat while `verified + failed + set_aside >= p_limit`.
  RD400 `limit_invalid` and `as_of_invalid`, as on issue.
- **What it takes:** accounts holding an `unverified` receipt that a statement line now decides, or whose 48 hours
  have run out, `for update of the account skip locked` (account first, as in 5.3), oldest receipt first.
- Per account, in its own subtransaction: lock its `unverified` receipts in id order, then apply the match in 5.2
  and settle the account.

## 7. Procedures

`rada_api` unless marked. Every member procedure starts with `tenancy.assert_member`, and every staff one with
`identity.assert_staff`. Every change is audited (`audit.record`, with before and after), and every editable row
carries a version: a stale write is RD409 `version_conflict` (B3, B4).

| Procedure | Who | Notes |
|---|---|---|
| `billing.feature_enabled(p_tenant, p_feature) returns boolean` | internal only, no grant (SEC-12: no actor; app's inventory gates nothing in Python) | Basic's keys while paused (Q5) or in a skipped period. With no account yet, or in the trial: the newest subscription's package now, otherwise Standard (Q14). Otherwise true when the key is in the `features` snapshot of the newest decided period that is not a skip (SEC-18: this also covers the gap before the next period is decided), or in that period's package's features now (B4: an addition applies at once, a removal from the next period). RD400 `feature_unknown`. Never null: `coalesce(..., false)` |
| `billing.features_for(p_actor, p_tenant) returns text[]` | any member (`fleet_view`) | The keys on now, so the app can hide what the procedures would refuse anyway |
| `billing.require_feature(p_tenant, p_feature)` | internal | RD403 `feature_off` (app's name); member procedures call it |
| `billing.damm_digit(p_digits text) returns smallint`, `billing.damm_ok(p_ref text) returns boolean` | internal, immutable | The same table as adapters' `damm_digit` and `damm_ok`, pinned by the shared vectors |
| `billing.day_start`, `day_of`, `period_at`, `period_terms`, `lines_for` | internal, no grant | Sections 3 and 4; the pytest reaches them through the `admin` fixture |
| `billing.packages_list(p_actor)` | any member or staff | Codes, names, terms now and any scheduled, features. Members see only active packages with terms in force (PM-3); staff see all |
| `billing.account_get(p_actor, p_tenant)` | owner (`billing_manage`), staff `customers_view` | Account number, the current period and the next start, the package and the unit price now and from the next period (D3), credit, pause state, the trial's end. RD404 `account_not_found` before the account opens (D5) |
| `billing.invoices_list(p_actor, p_tenant, p_before_boundary_on date, p_limit)` | the same | Keyset by `boundary_on`, newest first, at most 24 |
| `billing.invoice_get(p_actor, p_tenant, p_invoice)` | the same | With its lines, allocations and credit notes. RD404 `invoice_not_found` for another tenant's (no existence leak) |
| `billing.subscription_change(p_actor, p_tenant, p_package, p_version)` | owner `billing_manage` (step-up in the API), staff `customer_package_edit` | From the tenant's next period (Q6), or at once during the trial (Q14). A repeat replaces the pending choice. RD404 `package_not_found` for an unknown or inactive package; RD409 `package_not_ready` when it has no terms in force now (PM-3: terms are never removed, so it then has terms at every later start) |
| `billing.billing_from_set(p_actor, p_at, p_reason, p_version)` | staff `platform_settings` | PM-1. Audited with the reason. `p_at` less than `issue_settle` ahead is RD400 `from_invalid`. Once the stored instant is within `issue_settle` of `now()`, or past, it never moves (RD409 `billing_started`, SEC-17) |
| `billing.package_upsert(p_actor, p_code, p_name, p_rank, p_active, p_version)` | staff `packages_edit` | RD409 `package_required` when deactivating `basic` or `standard` |
| `billing.package_terms_set(p_actor, p_code, p_price_cents, p_period_days, p_due_days, p_from_at timestamptz default null)` | staff `packages_edit` | Null `p_from_at` means now. Earlier than `now()` is RD400 `from_invalid`. The price outside 0..10,000,000 is RD400 `amount_invalid`. `period_days` outside 1..366 (L7), or `due_days` outside 0..`least(period_days, 31)` (L6), is RD400 `period_invalid`. Returns the `from_at` used, so the panel can say "from each tenant's next period" |
| `billing.package_feature_set(p_actor, p_code, p_feature, p_on)` | staff `packages_edit` | Applies at once, by one person, as `package_terms_set` and `tenant_price_set` do; `features_added_7d` and `_1h` show an addition (6.4, the user's decision) |
| `billing.tenant_price_set(p_actor, p_tenant, p_package, p_price_cents, p_reason, p_from_at timestamptz default null)` | staff `customer_billing_edit` | As `package_terms_set` for `from_at` and the price (Q10). A null `p_price_cents` clears the override: the package's terms price applies again from `p_from_at` (D3). No owner path takes a price, total or quantity (B1) |
| `billing.tenant_prices_list(p_actor, p_tenant)` | staff `customers_view` | D3: each package's override in force now and every later one, cleared ones included |
| `billing.settings_get(p_actor)` | staff `packages_view` | D1: the one row, every field and its `version`, which `settings_set`, `billing_from_set` and `verify_mpesa_set` all take |
| `billing.settings_set(p_actor, ..., p_version)` | staff `packages_edit` | Each number within bounds; never `verify_mpesa` |
| `billing.verify_mpesa_set(p_actor, p_on, p_reason, p_version)` | staff `platform_settings` | Audited with the reason. While it is off, the daily reconciliation (5.9) is the only control on M-Pesa money, so the switch sits with the platform's own settings, not with billing rights (security's remark on draft 2) |
| `billing.set_aside_clear(p_actor, p_kind, p_ref)` | staff `customer_billing_edit` | Retries a set-aside account or payment now, after a fix; audited |
| `billing.invoice_extend(p_actor, p_invoice, p_due_on, p_reason, p_version)` | staff `customer_billing_edit` | Later dates only; settles the account (can lift a pause) |
| `billing.credit_note_create(...)` | staff `customer_billing_edit` | Under 5.7 (seeded 0 other approvers, so at once, Q15); RD409 `credit_too_large` |
| `billing.receipt_record(...)`, `receipt_assign(p_actor, p_receipt, p_tenant, p_version)`, `receipt_reassign(...)`, `refund_record(...)` | staff `customer_billing_edit` | Sections 5.4 to 5.8, each under 5.7 |
| `billing.approval_decide(...)`, `approval_withdraw(...)`, `approvals_list(...)`, `approval_rules_list(...)`, `approval_rule_set(...)` | staff holding the action's `permission` (`customer_billing_edit`, or `platform_settings` for rules); deciding needs someone other than the requester, and withdrawing is the requester's alone | Section 5.7. RD403 `same_approver`, `not_requester`; RD409 `approval_state`, `approvers_unavailable`, `version_conflict` |
| `billing.mpesa_receipts_for_day(p_actor, p_day, p_after_trans_id, p_limit)` | staff `customer_billing_edit` | Section 5.9; keyset on `trans_id`, at most 500 |
| `billing.reconciliation_record(p_actor, p_day, p_statement_receipts, p_statement_amount_cents, p_note) returns table(day, receipts, amount_cents, statement_receipts, statement_amount_cents, diff_receipts, diff_cents)` | staff `customer_billing_edit` | Section 5.9; Rada's side is computed, never input |
| `billing.collection_record(p_actor, p_shortcode, p_trans_id, p_amount_cents, p_trans_time, p_account_ref, p_reason)` | staff `customer_billing_edit` | Section 5.10, under 5.7 |
| `billing.set_aside_list(p_actor, p_after_kind, p_after_ref, p_limit)` | staff `customers_view` | `kind` (`account` or `payment`), the ref, `sqlstate`, `hint`, `attempts`, `first_at`, `retry_at`; keyset (security's R2) |
| `billing.receipts_held_list(p_actor, p_after, p_limit)` | staff `customers_view` | Keyset; payer masked as in `payer_masked`. The payer-typed `account_ref` comes back with control and bidi characters shown as `<U+202E>`-style marks, through one internal function, while the row keeps the raw text (SEC-29; adapters' reads) |
| `billing.preview_next(p_actor, p_from date, p_to date, p_after_boundary_on date, p_after_tenant uuid, p_limit)` | staff `packages_view` | `lines_for` for each account whose next boundary (`coalesce(next_mark_on, next_starts_on)`) falls in `[p_from, p_to)`, at most 31 days, read-only, keyset. The runbook's check before a busy day, and the panel's view of an edit's effect |
| `billing.pull_window(p_as_of)`, `statement_record(p_shortcode, p_lines)`, `job_verify_receipts(...)` | `rada_worker` | Path P, 0036 (V: Pull) |
| `billing.receipts_to_query(p_limit)`, `receipt_query_sent(p_receipt, p_query_ref)`, `receipt_status_apply(p_query_ref, p_trans_id, p_state, p_amount_cents)`, plus a reader and a mark over `payments.status_results` | `rada_worker` | Path S, the reversal watch: **deferred to integration, not in 0036** (D4). It needs Daraja's asynchronous result route, an HTTP route, and integration is deferred. The exact signatures come with it; until then a reversal is `payments.mark_reversed` by staff (5.5) |
| `core.collection_shortcode_add(p_actor, p_shortcode, p_kind, p_label)`, `collection_shortcode_set_advertised(...)`, `collection_shortcode_retire(...)` and `collection_shortcode_retire_approve(...)` | staff `platform_settings`; the approver is someone other than the requester | Section 5.1 and SEC-13 |
| `billing.job_issue_invoices`, `job_apply_receipts`, `job_invoice_reminders`, `job_invariants` | `rada_worker` | Section 6 |

New hints for `errors.md`:
- RD400: `feature_unknown`, `period_invalid`, `from_invalid`, `as_of_invalid`, `lines_invalid` (0036);
- RD403: `feature_off`, `same_approver`;
- RD404: `invoice_not_found`, `receipt_not_found`, `package_not_found`, `account_not_found`;
- RD409: `shortcode_reserved`, `shortcode_in_use`, `shortcode_unlisted`, `package_required`, `package_not_ready`,
  `billing_started`, `receipt_exists`,
  `receipt_state`,
  `credit_too_large`, `refund_too_large`, `approval_state`.

`amount_invalid` and `limit_invalid` exist already and gain these callers. Draft 4 adds RD400 `action_unknown` and
`rule_invalid` (which exists, for `core.security_alert`, and gains these callers), and RD409
`approvers_unavailable`. Draft 5 adds RD403 `not_requester` (`approval_withdraw`), and new callers of existing
hints: `filter_invalid` (`approvals_list`, an unknown state), `receipt_state` (`allocation_add`, SEC-28) and
`version_conflict` (`approval_rule_set`, D2).

Draft 5's second set adds adapters' hints: RD400 `method_invalid`, `reference_invalid` and `time_invalid`; RD404
`approval_not_found` (a dispatch bug only); RD409 `refund_exists`. `movement_open` becomes a caller of RD403
`same_approver` (SEC-31) and raises `approval_state` for a pending subject (item 29), so every staff movement can
return either.

### 7.1 Exact signatures and row types (app's B1, B2; adapters' four questions)

These are what CONTRACT.md publishes at 0034. Every row shape is a named type in `db/types/`, which
`assert_matches_type` pins; nested rows are separate set-returning reads, never jsonb arrays (B2). A staff
movement returns `table(id uuid, approval_id uuid)`: `id` when it applied, `approval_id` when it waits, never both.

**Row types:**
- `billing.package_t`: `code text, name text, rank integer, active boolean, price_cents integer, period_days integer,
  due_days integer, terms_from timestamptz, next_price_cents integer, next_period_days integer, next_due_days
  integer, next_from timestamptz, features text[], version integer`;
- `billing.account_t`: `tenant_id uuid, account_no text, trial_ends_on date, period_id uuid, period_kind text,
  period_starts_on date, period_ends_on date, next_mark_on date, next_starts_on date, package_now text,
  package_next text, applies_on date, price_cents integer, next_price_cents integer, credit_cents bigint,
  restricted_since timestamptz, restricted_for uuid, version integer`. `price_cents` is the current billable
  period's frozen unit price; `next_price_cents` is what the next period would charge as things stand
  (`period_terms` at `next_starts_on`, override or terms; D3);
- `billing.invoice_t`: `id uuid, tenant_id uuid, period_id uuid, boundary_on date, number text, status text,
  issued_at timestamptz, due_on date, clock_on date, total_cents bigint, credited_cents bigint, paid_cents bigint,
  reminded_step integer, version integer`;
- `billing.invoice_line_t`: `invoice_id uuid, vehicle_id uuid, plate text, period_id uuid, kind text, package_code
  text, from_on date, to_on date, amount_cents bigint`;
- `billing.allocation_t`: `id bigint, receipt_id uuid, invoice_id uuid, amount_cents bigint, reason text, created_at
  timestamptz`;
- `billing.credit_note_t`: `id uuid, invoice_id uuid, amount_cents bigint, reason text, created_by uuid, created_at
  timestamptz`;
- `billing.approval_t`: `id uuid, action text, tenant_id uuid, amount_cents bigint, subject text, ref_id uuid,
  payload jsonb, requested_by uuid, requested_at timestamptz, needed integer, approvals integer, state text,
  stale_reason text, decided_at timestamptz, version integer`;
- `billing.approval_rule_t`: `action text, label text, moves_money boolean, permission text, approvals_needed
  integer, above_cents bigint, delay interval, from_at timestamptz, set_by uuid, next_approvals_needed integer,
  next_above_cents bigint, next_delay interval, next_from_at timestamptz, version integer`. `next_*` is the one
  lowering waiting to take effect, if any (at most one, 5.7); `version` is the action's, for `approval_rule_set`
  (D2);
- `billing.settings_t` (D1): `trial_days integer, reminder_days integer[], pause_after_days integer, reminder_at
  time, mark_days integer, flag_bound_cents bigint, new_lookback_days integer, issue_settle interval, verify_mpesa
  boolean, billing_from timestamptz, version integer`;
- `billing.tenant_price_t` (D3): `package_code text, price_cents integer, reason text, from_at timestamptz, set_by
  uuid, set_at timestamptz, in_force boolean`;
- `billing.set_aside_t`: `kind text, ref text, sqlstate text, hint text, attempts integer, first_at timestamptz,
  retry_at timestamptz`;
- `billing.preview_line_t`: `tenant_id uuid, boundary_on date, vehicle_id uuid, plate text, kind text, package_code
  text, from_on date, to_on date, amount_cents bigint`;
- `billing.reconciliation_t`: `day date, receipts integer, amount_cents bigint, statement_receipts integer,
  statement_amount_cents bigint, diff_receipts integer, diff_cents bigint`;
- `billing.receipt_t` and `billing.mpesa_day_t`: adapters', with their block.

**Nullable columns (D5).** Every column not named here is never null.
- `package_t`: `price_cents`, `period_days`, `due_days` and `terms_from` while the package has no terms in force;
  the four `next_*` columns with nothing scheduled.
- `account_t`:
  - `trial_ends_on` with no trial (`trial_days` 0);
  - the four `period_*` columns while no period holds now (with `trial_days` 0, before the first midnight);
  - `next_mark_on` with no mark left;
  - `applies_on` when `package_next` equals `package_now`;
  - `price_cents` outside a billable period;
  - `restricted_since` and `restricted_for` while not paused.
  - `package_next` and `next_price_cents` are never null.
- `invoice_t`: none. An invoice is inserted when it is issued, so `issued_at` and `clock_on` are always set.
- `invoice_line_t`, `allocation_t`, `set_aside_t`, `preview_line_t`, `reconciliation_t`: none, except
  `set_aside_t.hint`.
- `credit_note_t`: `created_by`, for the system's `period_cut` note.
- `approval_t`: `tenant_id` (a rule change, a held receipt), `amount_cents` (an action that moves no money),
  `ref_id`, `stale_reason` (unless `stale`) and `decided_at` (while pending).
- `approval_rule_t`: the four `next_*` columns with no lowering waiting. `set_by` is null on the seed rows.
- `settings_t`: `billing_from` until go-live.
- `tenant_price_t`: `price_cents` on a row that clears an override.

**Payload keys, per action (D5).** `approval_t.payload` stays a `Mapping[str, object]` in Python. The panel may show
these keys:
- `credit_note`: `invoice_id` and `reason` (the amount is `amount_cents`);
- `approval_rule`: `action`, `approvals_needed`, `above_cents`, `delay` (ISO 8601), `reason` and `version`;
- `receipt_record`, `collection_record` and `refund`: `{}`. The typed row is `ref_id`, the pending receipt or the
  pending refund (adapters' choice 22);
- `receipt_assign`: `version` (the receipt's, at request);
- `receipt_reassign`: `version`, `from` (the old tenant) and `reason`.
- In both of the last two, `ref_id` is the receipt and `tenant_id` the new tenant.

**The `_apply` procedures.** One per action, named for it: `credit_note_apply` and `approval_rule_apply` (db's),
and `receipt_record_apply`, `collection_record_apply`, `receipt_assign_apply`, `receipt_reassign_apply` and
`refund_apply` (adapters'). Each returns null, or a hint: the money-in five return `receipt_state` or
`version_conflict`.

**Internal (no grant):**
- `billing.feature_enabled(p_tenant uuid, p_feature text) returns boolean` and `billing.require_feature(p_tenant
  uuid, p_feature text) returns void` (landed);
- `billing.day_start(p_day date) returns timestamptz`, `billing.day_of(p_at timestamptz) returns date`;
- `billing.period_at(p_tenant uuid, p_at timestamptz) returns table(period_id uuid, kind text, starts_on date,
  ends_on date)`;
- `billing.period_terms(p_tenant uuid, p_b date) returns table(package_code text, unit_price_cents integer,
  period_days integer, due_days integer, mark_days integer, features text[])`;
- `billing.lines_for(p_tenant uuid, p_boundary date) returns setof billing.preview_line_t`;
- `billing.account_settle(p_tenant uuid) returns void`. It takes the account row `for update` itself (free when the
  caller holds it). A caller that touches the tenant's invoices or receipts before settling locks the account
  first. No exception handler, so it opens no subtransaction (L7);
- `billing.movement_open(p_actor uuid, p_action text, p_tenant uuid, p_amount_cents bigint, p_subject text, p_ref
  uuid, p_payload jsonb default '{}') returns uuid` (5.7; null means apply now; `p_subject` is new in draft 5);
- `billing.<action>_apply(p_approval uuid, p_approved boolean) returns text`, one per action (5.7): null when it
  applied, or on a reject; otherwise the hint of the failed re-check, after undoing as a reject does (draft 5; was
  `void`);
- `billing.allocation_add(p_receipt uuid, p_invoice uuid, p_tenant uuid, p_amount_cents bigint, p_reason text)
  returns void` (5.3; no lock, no exception handler).

**`rada_api`, members and staff:**
- `billing.features_for(p_actor uuid, p_tenant uuid) returns text[]`;
- `billing.packages_list(p_actor uuid) returns setof billing.package_t`;
- `billing.account_get(p_actor uuid, p_tenant uuid) returns billing.account_t`;
- `billing.invoices_list(p_actor uuid, p_tenant uuid, p_before_boundary_on date default null, p_limit integer
  default 24) returns setof billing.invoice_t` (keyset by `boundary_on`, 1 to 24);
- `billing.invoice_get(p_actor uuid, p_tenant uuid, p_invoice uuid) returns billing.invoice_t`, and with the same
  gate `billing.invoice_lines(...) returns setof billing.invoice_line_t`, `billing.invoice_allocations(...) returns
  setof billing.allocation_t`, `billing.invoice_credit_notes(...) returns setof billing.credit_note_t`, each
  `(p_actor uuid, p_tenant uuid, p_invoice uuid)`;
- `billing.subscription_change(p_actor uuid, p_tenant uuid, p_package text, p_version integer) returns
  table(applies_on date, version integer)`.

**`rada_api`, staff only:**
- `billing.billing_from_set(p_actor uuid, p_at timestamptz, p_reason text, p_version integer) returns integer` (the
  new version);
- `billing.package_upsert(p_actor uuid, p_code text, p_name text, p_rank integer, p_active boolean, p_version
  integer default null) returns billing.package_t` (null version creates);
- `billing.package_terms_set(p_actor uuid, p_code text, p_price_cents integer, p_period_days integer, p_due_days
  integer, p_from_at timestamptz default null) returns timestamptz`;
- `billing.package_feature_set(p_actor uuid, p_code text, p_feature text, p_on boolean) returns void`;
- `billing.tenant_price_set(p_actor uuid, p_tenant uuid, p_package text, p_price_cents integer, p_reason text,
  p_from_at timestamptz default null) returns timestamptz` (a null `p_price_cents` clears the override, D3);
- `billing.tenant_prices_list(p_actor uuid, p_tenant uuid) returns setof billing.tenant_price_t` (by package, then
  `from_at`; at most one row in force per package, and every later one);
- `billing.settings_get(p_actor uuid) returns billing.settings_t`;
- `billing.settings_set(p_actor uuid, p_trial_days integer, p_reminder_days integer[], p_pause_after_days integer,
  p_reminder_at time, p_mark_days integer, p_flag_bound_cents bigint, p_new_lookback_days integer, p_version
  integer) returns integer`. Every field is required (no partial update). `issue_settle` is not settable: it
  guards the settle window, so only a migration changes it;
- `billing.verify_mpesa_set(p_actor uuid, p_on boolean, p_reason text, p_version integer) returns integer`;
- `billing.invoice_extend(p_actor uuid, p_invoice uuid, p_due_on date, p_reason text, p_version integer) returns
  billing.invoice_t`;
- `billing.credit_note_create(p_actor uuid, p_invoice uuid, p_amount_cents bigint, p_reason text) returns table(id
  uuid, approval_id uuid)`;
- `billing.approval_decide(p_actor uuid, p_approval uuid, p_approve boolean, p_reason text, p_version integer)
  returns billing.approval_t`;
- `billing.approval_withdraw(p_actor uuid, p_approval uuid, p_reason text, p_version integer) returns
  billing.approval_t`;
- `billing.approvals_list(p_actor uuid, p_state text default 'pending', p_after_requested_at timestamptz default
  null, p_after_id uuid default null, p_limit integer default 50) returns setof billing.approval_t` (1 to 100).
  Oldest first, keyset `(requested_at, id)`, for every state (D5). It lists only the actions whose `permission`
  the actor holds. An unknown state is RD400 `filter_invalid`;
- `billing.approval_rules_list(p_actor uuid) returns setof billing.approval_rule_t` (one row per registered
  action);
- `billing.approval_rule_set(p_actor uuid, p_action text, p_approvals_needed integer, p_above_cents bigint, p_delay
  interval, p_reason text, p_version integer) returns table(id uuid, approval_id uuid)` (`p_version` is new in
  draft 5, D2);
- `billing.set_aside_list(p_actor uuid, p_after_kind text default null, p_after_ref text default null, p_limit
  integer default 50) returns setof billing.set_aside_t`, and `billing.set_aside_clear(p_actor uuid, p_kind text,
  p_ref text) returns void`;
- `billing.reconciliation_record(p_actor uuid, p_day date, p_statement_receipts integer, p_statement_amount_cents
  bigint, p_note text) returns billing.reconciliation_t`;
- `billing.preview_next(p_actor uuid, p_from date, p_to date, p_after_boundary_on date default null, p_after_tenant
  uuid default null, p_limit integer default 50) returns setof billing.preview_line_t`. `p_limit` counts accounts
  (1 to 100), and every line of an account taken is returned;
- the money-in procedures (`receipt_record`, `receipt_assign`, `receipt_reassign`, `refund_record`,
  `collection_record`, `mpesa_receipts_for_day`, `receipts_held_list`, the four `core.collection_shortcode_*`):
  adapters' exact signatures, from their drafts, published with 0034. Each movement returns `table(id uuid,
  approval_id uuid)`.

**`rada_worker`:** the four jobs with the signatures in 6.1 to 6.4; 0036 adds path P's.

## 8. Feature gates (app's inventory, B2)

- **Rule: gate what a tenant sees or starts, never what the platform records.**
  - Nothing on the ingest path, the trip engine, the matcher, the inbox, the notice path, the SMS budget or the
    prunes calls `feature_enabled`.
  - A Basic or paused tenant loses no data, and an upgrade shows its history at once.
- **Keys, seeded (Q7):** `payments`, `alerts` and `reports` (Standard); `learned_places`, `remote_commands` and
  `reports_csv` (Premium adds them). `can_fuel` is added with the feature, after ops' bench check. Basic's
  tracking and trips have no key, because they cannot be switched off.
- **The places:** as in app's table (`requests-to-db.md`, "feature gates"). In short:
  - `payments` gates the money reads and cash hand-in. On `trips.trip_row`, `expected_for_route` and the trip
    reads it is a property gate: money columns null, the trip never refused.
  - `alerts` gates the alert reads and `alerts.job_trip_payment_alerts`, in its tenant join. The job needs
    `payments` as well, because the alert is about money and its payload carries `taken_cents` (0037, agreed by db
    2026-10-27).
  - `learned_places` gates the four member procedures. Observation is recorded for every tenant (app's
    recommendation, accepted: an upgrade shows places at once, and the cache absorbs the geocoding).
  - `remote_commands` gates `devices.enqueue_command` on the tenant path only.
  - `reports` and `reports_csv` gate the report reads (`reports.md`).
- **When it is checked.** At call time, against the current period's package, the pause included. So "from the
  next period" and the overdue drop need no extra job.
- **Billing notices reach a Basic or paused tenant.** `alerts.recipient_entitled` checks the role's permission
  and the scope, never the package. Billing notices carry `billing_manage` and no plate, so they reach the
  unscoped owners. A pgTAP pins this for a paused Basic tenant.
- **The gates themselves are migration 0037, app's, after billing lands.** They are repeatable edits to the
  procedures' bodies, with no grant and no signature change, and `feature_off` exists already. So they need no
  stepped landing (B5, D4). `payments`' money reads are gated in worker's 0035.

## 9. Notices (adapters' templates, Q4)

The five messages are accepted by the user as written, `pause_on` included (adapters, 2026-10-26).

| Template | When | Params | Dedupe key |
|---|---|---|---|
| `billing.invoice_issued` | at issue, when the invoice is open | `account`, `amount_cents`, `due_on`, `paybill` | `invoice:<id>:issued` |
| `billing.invoice_due_soon` | a step before the due date (offset < 0) | the same | `invoice:<id>:d<offset>`, e.g. `d-2` |
| `billing.invoice_due` | the step on the due date (offset 0) | the same | `invoice:<id>:d0` |
| `billing.invoice_overdue` | a step after the due date (offset > 0) | the same plus `pause_on` (adapters' N2) | `invoice:<id>:d3`, `d7` |
| `billing.features_paused` | at the pause | `account`, `amount_cents`, `paybill` | `account:<tenant>:paused:<invoice>` |

- **The template follows the step's sign, and the key its day offset, never its place in `reminder_days`
  (adapters' N1).** A changed setting therefore never shifts a template or reuses a key. `reminded_step` stores
  the offset last sent.
- **Types (adapters' build):**
  - `account` and `paybill` are JSON strings (`Digits(6,6)` and `Digits(5,7)`; a number is refused
    `not_digits`);
  - `amount_cents` is an integer;
  - `due_on` and `pause_on` are `'YYYY-MM-DD'`.
- **`amount_cents` (PM-5):**
  - in `invoice_issued`, the outstanding on every open invoice of the account due on or before this one's
    `due_on` (SEC-20). With no older invoice open, that is its own amount, so a catch-up's one SMS clears
    everything it names;
  - in a reminder, the outstanding on every open invoice of the account due on or before the later of the step's
    day and the reminded invoice's `due_on`. So paying the SMS's amount clears everything due, which matters with
    short periods;
  - in `features_paused`, the same, as at the pause.

  The wording is unchanged: `due_on` is the reminded invoice's, the earliest due.
- `paybill` comes from the advertised row of `core.collection_shortcodes`, never free text.
- Recipients are every active owner member (`billing_manage`).
- Severity is `info`, except `features_paused`, which is `warning`.
- The expiry is 7 days, inside `alerts.check_notice`'s bound.
- The invoice number is never sent by SMS: it is phone-shaped.
- **A known limit (adapters' R2).** The adapter refuses any payment above `RADA_PAYMENTS_MAX_AMOUNT_CENTS` (KES
  500,000) before the inbox. That equals 200 Premium vehicles in one period at the seeded price. A tenant that
  size pays in parts until the cap is raised for billing; the statement says so.
- **Later, not scheduled:** the user wants staff to edit SMS wording in the panel. Adapters' sketch is a
  per-template override stored by db: staff-only (`platform_settings`), audited and versioned. Nothing in this
  spec blocks it.

## 10. Recovery matrix

| Operation | Consequence stated | Audited | Reversible, and how |
|---|---|---|---|
| Issue run | `preview_next` before a busy day | yes, with an event | a wrong invoice is credited, never edited; the run can be stopped with `JOBS_OFF` and resumed without doubles |
| A row set aside by a job | its code, in the gauge and `set_aside_clear` | yes | fix the cause, then clear it, or let it retry on its own |
| Package terms, tenant price or package change | the `from_at` used, in the response; it reaches each tenant at its next period | yes, before and after | set again with a later `from_at`; a running period never changes |
| Credit note | amount and invoice | yes; `solo_over_bound_1d` and `_7d` in the gauge | irreversible on purpose: there are no debit lines (section 12), so a credit given in error stays given. One person may give it (Q15), so the audit and the check are the guard |
| Pause | SMS to the owner | yes, with an event | lifted by a payment, a credit or an extension |
| Receipt assign, reassign, refund | names the tenant, or the M-Pesa reference and amount; a second staff member above the bound | yes, on both tenants for a reassignment | a wrong assignment is reassigned (5.8); a refund is irreversible on purpose, because the money has left |
| Collection shortcode added | refused if it was ever a vehicle target | yes | never removed; `advertised` off |

## 11. Tests (pgTAP, `tests/billing/*.sql`)

- **Days and periods.**
  - `day_start` and `day_of` at 23:59:59.999999 and 00:00:00.
  - A link opened 1 µs before and 1 µs after `b`.
  - A run at `b`, at `b` plus a day and twice gives identical lines, one invoice and a second run that issues 0.
  - Changing the tenant's status, a package's terms, a tenant price or the subscription between `b` and the run
    leaves the invoice the same (BW-3).
  - A package's period changed from 30 to 7 days: the tenant's running period keeps 30, the next is 7, and the
    chain has no gap.
  - Two tenants with different anchors, each billed on its own day.
  - `period_at` at every boundary, and no row for an undecided instant.
  - `due_days` above `period_days` is `period_invalid`; a past `from_at` is `from_invalid`.
- **Skips (Q16).**
  - A tenant suspended at `b` gets no invoice. Reactivated on day 10 at 14:00, its next period starts at 00:00
    on day 11.
  - After 100 days of downtime, one pick decides the whole skip.
  - A skip's `ends_on` grows on a later pick; any other change to a period is refused.
- **Worker's pre-mortem (PM-1 to PM-5).**
  - With `billing_from` null, no account opens. An account opened 60 days after `d0`, with `billing_from` today,
    issues nothing before today, and its trial starts today (Q18's recommendation).
  - An invoice issued 20 days after its `due_on` pauses no earlier than `pause_after_days` after its issue day,
    and gets its +3 and +7 steps from the issue day.
  - A three-period catch-up enqueues one "issued" SMS, and `issued_past_due` counts the late ones.
  - A subscription to a package whose terms start later is `package_not_ready`. A forced one bills `basic` and is
    audited, and the next pick goes on.
  - A hand-written overlapping period is refused by the exclusion constraint. Growing a skip that is not the tail is
    refused.
  - A reminder's amount covers every open invoice due by its day.
  - `period_days` 367 is `period_invalid` (L7), and so is `due_days` 32 on a 365-day package (L6).
- **Marks (3.6; L1, L2, L5; SEC-16).**
  - A 59-day period has no mark and a 60-day period one, at day 30; `next_mark_on` follows.
  - On a 365-day package, unlink at `b` minus 1 minute and relink at `b` plus 1 minute: an addition line at the
    first mark, from `b`, priced by 3.6's formula, never a year later.
  - A vehicle added on day 40 pays from the day-60 mark to the end, half up.
  - An upgrade on day 45 cuts at day 60: a `period_cut` note of 3.6's floor, the new period starts at day 60, and
    `cut_credit_mismatch` is 0. Upgrade, downgrade and upgrade again credits once; a downgrade never cuts.
  - A tenant suspended at a mark: the mark decides nothing, and the next start is skipped.
  - `feature_enabled` changes at the cut, with the new period's snapshot.
- **The engine (5.7; SEC-14, SEC-15, SEC-19).**
  - Every registered action has a dispatch branch.
  - With reassignment at 1 above the bound, a lone reassignment above it waits, and its requester cannot approve
    it (`same_approver`). A second vote by the same approver is `approval_state`.
  - With `needed` 2, two approvers apply it once; two deciding at once apply it once (two-session harness).
  - A pending approval keeps its frozen `needed` after the rule is lowered.
  - A lowering applies only after its own approval, then after the lowered rule's `delay`; a count above the
    eligible staff is `approvers_unavailable`; an owner is refused.
  - A rejected cash receipt is `held` (`approval_rejected`); a rejected refund is `rejected`.
  - Seven daily solo credits of KSh 2,400 to one tenant count in `solo_over_bound_7d` and not in `_1d`.
- **Security's Lows.** `billing_from_set` 10 minutes before the stored instant is `billing_started`, and 5
  minutes ahead is `from_invalid` (SEC-17). One minute after a trial ends, with nothing decided, the trial's
  features apply, and every kind of last period gives a non-null answer (SEC-18). A three-period catch-up's one SMS
  amount pays all three (SEC-20). `clock_on` follows `invoice_extend` (SEC-21).
- **Draft 5 (security's third pass, SEC-28, and app's D1 to D3).**
  - SEC-22: under the seed, `approval_rule_set` by one staff member returns an approval id and changes no rule.
    `approval_rule_set('approval_rule', 1, 100, ...)` is `rule_invalid`.
  - SEC-23: on a 365-day package, a vehicle new on day 10 is unlinked a minute before each mark and relinked a
    minute after. It gets an addition at the day-60 mark, from day 30, and its first block stays free. The same
    vehicle swapped to another device on day 12 is still new for that block.
  - SEC-24: a refund of credit is requested, an issue settles, then the refund is approved. The issue left the
    reserved amount alone, so the refund applies and `receipt_overallocated` is 0. A refund whose receipt was
    reversed meanwhile ends `stale` (`receipt_state`), with its reserve given back. A second pending request on the
    same receipt is `approval_state`. A reversal while a reassignment is pending ends it `stale`. The requester
    withdraws, another staff member cannot (`not_requester`), and `approval_pending_1d` is 0.
  - N3: a change with more approvers and a higher bound is a lowering, and waits the delay.
  - SEC-25: a lowering approved with its 1-day delay, then a raise applied at once: after the day, the raise is
    still in force, and `approval_rules_list` shows no lowering waiting.
  - SEC-26: with one eligible holder, `approval_rule_set` is `approvers_unavailable` at request, and so is a cash
    receipt above the bound with one finance member. A lowering waits the lowered rule's delay, whatever `p_delay`
    says.
  - SEC-27: a tenant suspended for a minute over the day-60 mark. The vehicles first linked in days 30 to 60 are
    billed at the day-90 mark, from day 30.
  - SEC-28: `allocation_add` on a held receipt, or for another tenant's invoice, is `receipt_state`. A tenant change
    on a receipt with allocations is `billing_immutable`. A seeded misplaced row counts in `allocation_misplaced`.
  - D2: two staff each request a change to one action's rule. The second request is `approval_state`, and a stale
    `p_version` is `version_conflict`.
  - D1 and D3: `settings_get` returns the version `settings_set` takes. A cleared tenant price bills the package's
    terms price from its `from_at`, and `account_t.next_price_cents` shows it beforehand.
- **Draft 5's second set (adapters' procedures, security's review section 13).**
  - Item 29: while a receipt assignment waits, a refund of the same receipt below the bound is `approval_state`,
    and nothing is reserved. The same refund applies at once after the assignment is decided.
  - SEC-31, at the seeded bound: A records KSh 2,000 cash (applies), then another KSh 2,000 (waits), and B rejects
    it. A assigning that held receipt is `same_approver`, on the same day and on the next. C assigning it at
    KSh 100 waits for approval, and A may approve it. After it is applied, A's refund of that receipt's credit
    follows the rule as usual. A rule change that B rejected bars B's next change to that action, and C's applied
    change ends the bar.
  - SEC-32 (security's four, review section 14): A withdraws the waiting second entry instead, and then both A's
    and C's assignments of it wait. A records, B rejects, C asks to assign and D rejects C, and A is still
    `same_approver`. After an applied request on the subject, both the wait and the refusal end. A rule change
    withdrawn and proposed again waits, even with `approval_rule` lowered to 0. A withdrawal and a stale end both
    set `decided_at`.
  - SEC-33 (security's two, review section 14): A records, and B rejects. C's KSh 100 refund of it applies with
    D's approval. A's assignment of the rest is still `same_approver`, and C's waits. After D approves C's
    assignment, the run ends. The N2 trigger refuses an update of `ends_run`, and an insert without it fails.
  - SEC-29: an account text of `123 456`, of `12345` and a full-width 6 (U+FF16), or of `123456` with a zero-width
    space (U+200B) is held `reference_invalid`; `123456` with spaces round it is read. The cases build the
    characters with `chr()`, so none sits in the file.
  - 32(b): a staff `collection_record` of KSh 5,000 for a TransID, then the real confirmation for KSh 500. The
    inbox row is a duplicate, and `collection_duplicate_mismatch` is 1 at once. A Safaricom retry with the same
    body counts 0. Once the receipt is active, a mismatch older than 7 days counts 0.
  - Adapters' amendments: a staff M-Pesa entry for a number that names nobody is `pending` with no tenant, then
    held after approval. A pending entry whose payment is reversed ends `reversed`, and its request ends `stale`.
- **Short periods (3.5).**
  - A 1-day period with due 0: no "due soon" after the issue SMS.
  - Three open invoices give one reminder a day, for the earliest due.
- **Isolation (BW-1).** A page holding one failing row processes the others. The failing row is set aside with
  its code, skipped until its retry time, and counted.
- **Subtransactions (L7).** A full page of 50 leaves `subxact_overflowed` false.
- **Pause (BW-2, L3).**
  - A stuck fare inbox row does not block a pause.
  - A stuck `daraja_billing` row does, and so does an unreceipted collection payment.
  - The pause falls at 08:00 on day +14, not at midnight.
- **Starvation (BW-4).** With `p_limit + 1` accounts, all with nothing due but one at the end, that one is
  reminded on the first pass.
- **Accounts (L1).** Two issue runs at once open each account once.
- **Security's cases** (the full list is in their report, under each finding):
  - SEC-02: a cash receipt of 3,000 waits, and so does a held receipt of 3,000 assigned. Two of 2,000 by one
    requester on one day: the second waits. The requester approving their own is `same_approver`.
  - Q15: under the seeded rule a credit note of any size applies at once, and `solo_over_bound_1d` counts it above
    `flag_bound_cents`.
  - R1: a receipt at 00:30 belongs to that calendar day, not the operating day before; `reconciliation_record`
    computes Rada's side and returns the difference.
  - R3: `collection_record` then a late confirmation of the same TransID gives one receipt; an unlisted
    shortcode is `shortcode_unlisted`.
  - The drain: an `unverified` receipt holds its own tenant's pause and no other; a payment with no receipt
    holds every pause due after it.
  - SEC-03, path P: a statement line with the same TransID, shortcode and amount makes the receipt `active`; a
    different amount holds it; none after 48 hours holds it; a conflicting later line never overwrites. Path S:
    an unknown `query_ref` is refused, and a matching one decides.
  - SEC-04: a collection payment not yet receipted blocks the pause, and so does one received 10 s before the
    pass. One received after the pause instant does not block it, and is then lifted by `account_settle`.
  - SEC-05: a run at `b` + 1 minute decides nothing, and one at `b` + 15 minutes decides. `link_unbilled` counts a
    seeded missing line.
  - SEC-06: a new vehicle linked on day 15 with its device swapped on day 16 is free. One unlinked on day 16 and
    relinked on day 20 is free. 23:59 to 00:01 across `b` is still billed.
  - SEC-07: a reassignment reopens A's invoice and pays B's. Two reassignments in opposite directions at once do
    not deadlock (two-session harness).
  - SEC-08: a partial refund leaves the rest as credit, and a reversal after a refund changes no invoice.
  - SEC-13: a retired shortcode routes by `trans_time`, and retiring needs a second staff member.
- **Adapters' cases:**
  - A till cannot be advertised, and a second advertised paybill is refused.
  - Adding a shortcode sends its billing-URL `mismatch` rows back to `parsed`.
  - Template params are strings for `account` and `paybill`.
  - The Damm vectors: a Postgres pytest reads `tests/adapters/vectors/damm.json` and calls the SQL function
    through the `admin` fixture. It is internal, with no grant.
- **C3.**
  - Unlink at 23:59:59 and relink at 00:00:01 gives an arrears line on the next invoice, at the previous
    period's price.
  - A new plate on a new device is free.
  - The same device under a new plate is billed.
  - A device swap is one line.
  - A vehicle retired mid-period keeps its line.
  - The unique `(vehicle_id, period_id)` refuses a second line.
  - A vehicle last seen 61 days before is new; 59 days, not new.
- **Trial.**
  - No invoice inside the trial; the first period starts at its end.
  - A package chosen during the trial is billed from the first period, and its features apply at once.
  - Unlinking everything and relinking never restarts the trial.
- **Intake (A1, A2, A5).**
  - Setting a target to a listed shortcode is refused, and adding a shortcode once used as a target is refused.
  - Every way a listed shortcode can arrive (billing URL, fare URL, any account ref) ends as a receipt and never as
    a fare.
  - A billing-URL body with a tenant's shortcode is a `mismatch`, and the invoice stays unpaid.
  - One TransID twice is one receipt.
  - `assign_unmatched` refuses a collection row.
- **Money (C5).**
  - Underpayment leaves the invoice partly paid.
  - Overpayment becomes credit, which applies at the next issue.
  - A combined payment covers two invoices, oldest first.
  - A bad check digit is held.
  - A reversal reopens the invoice.
  - A credit on a paid invoice releases the surplus to credit.
- **D1.**
  - Paid 23:59:59 on the due date and arriving 00:10 is on time.
  - A TransTime 8 days before arrival is held.
  - A stuck inbox row blocks the pause.
- **Races (D2, D3).** Two sessions run in the concurrency harness `tests/core` already has for the outbox:
  - two issue runs at once give one invoice per period;
  - a payment committing while its invoice is issued is applied once;
  - a terms edit committing across `b` lands on one side of it only.
- **Authorization (B1).**
  - Every billing-changing procedure refuses an owner.
  - A finance user cannot set a package's terms.
  - Another tenant's invoice is `invoice_not_found`.
- **Gates (B2).**
  - A paused tenant's positions, trips and fares are still recorded.
  - `feature_enabled` is Basic while paused and in a skip, and back on payment.
  - A billing notice reaches a paused Basic owner.
  - A Python source test lists every procedure that calls `feature_enabled` against an allowlist, so a gate on
    the ingest path fails a test.
- The grants, conventions and RLS suites take the new procedures and tables, as usual.

## 12. Deliberately not built

- Debit notes (under-billing). Links cannot be backdated, so under-billing comes only from a price set too low,
  which is set again for the next period.
- Pro-rating (Q2), including on a package change or a changed period.
- Arrears across a skip (3.4).
- STK push and the M-Pesa reversal API (adapters, later, a product call).
- `alerts.notification_cancel`.
- VAT and eTIMS (Q8).
- A billing share of the SMS budget (section 6.5).
- Staff-edited SMS wording (section 9; later, adapters' sketch).

## 13. Work split and order

**Draft 4, the user's split (2026-10-26):** 0034 db (billing core, with adapters' money-in tables pasted in; one
author), 0035 worker (reports), 0036 adapters (money-in procedures and Pull), 0037 app (the section 8 gates).
ops-and-security reviews each batch. App writes `rada/billing`, including `BillingJobs` in `rada/billing/jobs.py`
(the four jobs, then path P's `pull_window`, `statement_record` and `job_verify_receipts`), which worker composes
(B6).

**Draft 5 moves nothing between sessions.** db writes `allocation_add`, `approval_withdraw`, `settings_get` and
`tenant_prices_list` into 0034. Adapters' `_apply` procedures return `text` and pass `p_subject` to
`movement_open`. Their refunds reserve at request, and their receipt guard refuses a tenant change while
`allocated_cents > 0`. Path S is not in 0036. 0037 needs no stepped landing.

**Draft 5's second set moves nothing either.** Item 29 and SEC-31 are db's, in `movement_open`, which keeps its
signature. `collection_duplicate_mismatch` is db's, in `job_invariants`. Adapters' movement headers add RD403
`same_approver` from `movement_open`, and their stub of it takes both rules for their cases. SEC-33's `ends_run` is
db's column and seed, and adapters' stub reads it the same way.

The draft 3 order, kept for the record:

1. **db:** migration 0034 and the procedures, pgTAP, CONTRACT.md, errors.md, grants, ADR-0035 (the ledger, the
   collection list, per-tenant periods with the frozen-boundary run, and verification), and
   `docs/runbooks/db-billing.md`. Pre-validated as usual, landed in two steps around app's pending names. Then
   0035 (reports), then 0036 (verification) after the user's answer to V.
2. **worker:** the job rows and the invariant gauge, after the signatures land; `the-fool` on the period model;
   the reliability review.
3. **adapters:** the five templates, the typed params and the Damm helper are built and accepted. With V = Pull:
   `pull(shortcode, start, end)` with cassettes, and the registration step in `daraja.md`.
4. **worker and adapters, before the first real tenant pays (SEC-03):** the verification loop of the chosen path.
5. **app:** the `rada/billing` wrappers; later the routes (deferred), the staff panel's package editor and the
   billing URL.
6. **ops-and-security:**
   - the money, race and business-logic review of draft 1 (done, 7/10) and of this draft's period model and Q15;
   - the daily reconciliation step in the runbook (5.9);
   - the alert rules 46 to 48 and the gauge (done), taking this draft's new checks by exclusion;
   - the billing runbook (`billing-runs.md`, done): a re-run, a credit (nothing is reissued: one invoice per
     period), a misdirected payment, a skip and the return.
7. **db plus app, after billing:** the gates in section 8, as a stepped batch.

## 14. Gate notes (CLAUDE.md)

- **engineering-standards.**
  - Integrity: the matrix in section 2, now with the period chain.
  - Safety: the recovery matrix.
  - Scalability: every job and list is bounded and keyset-paged, and a skip of any length is one pick.
  - Tell-Don't-Ask: `account_settle` owns the account's transitions.
  - DRY: one day function, one period function, one terms function and one lines function.
  - Extensibility: packages, terms, features and prices are data. VAT joins the terms when eTIMS comes.
- **clean-architecture.** Billing depends on `core`, `tenancy`, `fleet` and `payments`. Payments and fleet depend
  only on `core.collection_shortcodes`, never on billing. That is why the list lives in `core`.
- **architecture-designer.** ADR-0035 is written at landing, with the alternatives:
  - a separate billing inbox, which loses the cross-ledger uniqueness of the TransID;
  - pure arrears billing, which contradicts Q2;
  - per-invoice references, which make partial and combined payments harder to apply;
  - for periods, a fixed rhythm (anchor plus k periods), which breaks on a changed length or a return from a skip;
    the stored chain is chosen;
  - for verification, Transaction Status alone, which waits for the routes; Pull is recommended (V).
- **Challenge mode, reading the methods only, no traffic.** testing-for-business-logic-vulnerabilities and
  exploiting-race-condition-vulnerabilities were used. Each attack became a rule or a pgTAP case:
  - price or quantity from the client: B1;
  - workflow skips: the state checks;
  - a coupon-style double apply: unique keys and the account lock;
  - the trial reset: the account row is kept for good;
  - TOCTOU between a payment and the issue: the lock order;
  - TOCTOU between a terms edit and a period start: `from_at` never in the past, plus the settle window.
- **Gaps left on purpose.**
  - `the-fool` ran on the period model (worker, PM-1 to PM-5, all taken; PM-2 is Q19 to the user).
  - `btree_gist` must be allowed on the managed cluster and kept by the restore drill (ops to confirm). It is a
    trusted extension in PostgreSQL 13 and later; ops checks DigitalOcean's supported list.
  - The race tests need the two-session harness, and the run's `EXPLAIN` waits for seeded data (database-optimizer
    at build time).
  - The threat-modeling skill is security's, in their review.
