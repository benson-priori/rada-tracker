# Billing runs and Rada's own money

This runbook covers alerts 46 to 50, and alert 38 or 39 when a billing job is overdue. Rada bills each tenant in
advance, into Rada's own paybill, one period at a time. Each tenant's period starts at a Nairobi midnight on its own
day and lasts as many days as its package says.

This file follows billing draft 6 (`docs/specs/billing.md`) and migrations 0034 and 0036. Its check names
are the 36 of `billing.job_invariants`, as the worker exports them (`BILLING_CHECKS` in `rada/worker/jobs.py`). When db renames
one, this file follows.

The worker does the work:

| Job | Runs | Does |
|---|---|---|
| `billing.job_issue_invoices` | every 15 min | opens accounts, decides each period from 15 minutes after it starts, and issues the invoice (or a skip) with its SMS |
| `billing.job_apply_receipts` | every minute | turns money paid into Rada's paybill into receipts and applies them to invoices |
| `billing.job_invoice_reminders` | every 30 min | the reminder SMS before and after the due date, and the pause once the grace has passed |
| `billing.job_invariants` | every 15 min | the checks behind alerts 46 to 50, as `rada_billing_invariant_failing{check}` |
| `billing.verify_pull`, the Pull loop | every 5 min (`RADA_WORKER_BILLING_PULL_INTERVAL_SECONDS`, default 300), once a deploy runs it | pulls Rada's paybill statement and verifies receipts against it, calling `billing.job_verify_receipts` in each run |

Every alert here goes to the developer, never to a tenant. Tenants hear only the product's own SMS.

## How to run a step

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
```
- **Reads as the worker:** `psql "$RADA_DB_WORKER_DSN"`. `select * from billing.job_invariants();` gives the
  counts behind the gauge as of now; it only counts.
- **Staff steps:** these are `rada_api` procedures that check a staff actor. Until the staff screens come with
  integration, connect with `psql "$RADA_DB_API_DSN"` and pass your own staff user id as `p_actor`. Every call is
  audited under that id. Use the API role, not the owner: the owner can write the tables directly, and nothing
  here needs that.
- **Approvals:** a staff money movement above the approval bound waits for a second staff member (section J).
  Credit notes do not (Q15); `credit_notes_over_bound_1d` watches them instead (section M).

## Which section

| Alert | Check | Section |
|---|---|---|
| 46 | `paid_mismatch`, `net_mismatch`, `receipt_overallocated`, `allocation_misplaced`, `cut_credit_mismatch`, `period_chain_broken` | G |
| 47 | `undecided_after_0600`, `issued_past_due` | C |
| 47 | `set_aside` | E |
| 47 | `collection_unreceipted_5m`, `receipt_unverified_1h`, `pause_blocked_1h` | F |
| 47 | `action_overdue_1h`, `link_unbilled` | H |
| 47 | `mpesa_unreconciled_48h`, `statement_unmatched_1h`, `statement_conflict`, `collection_duplicate_mismatch` | L |
| 47 | `receipt_off_over_ceiling_1h` | L2 |
| dashboard | `receipt_off_over_ceiling_7d` | L2 |
| 50 | `statement_pull_late_30m` | L5 |
| 47 | `solo_over_bound_1d`, `solo_over_bound_7d` | M |
| 48 | `receipt_held_1d` | I |
| 48 | `approval_pending_1d` | J |
| none | an owner disputes an invoice | K |
| 47 | `skip_short_2d` | N |
| none | a tenant is suspended, closed or reactivated | N |
| 49 | `paybill_advertised_1h` | O1 |
| 47 | `price_below_terms_1h`, `invoice_extended_1h`, `terms_lowered_1h`, `features_added_1h` | O2 |
| dashboard | `price_below_terms_7d`, `invoice_extended_7d`, `paybill_advertised_7d`, `terms_lowered_7d`, `features_added_7d` | O2 |

## First checks

```
curl -s 127.0.0.1:9103/metrics | grep -E 'rada_billing_invariant_failing|rada_job_(runs_total|last_success_timestamp_seconds)\{job="billing'
journalctl -u rada-worker --since -2h --no-pager -o cat | jq -c 'select(.event == "worker.job" and ((.job // "") | startswith("billing.")))' | tail -20
grep RADA_WORKER_JOBS_OFF /etc/rada/env
```
Each `worker.job` line carries `result`, the `error` code on a failure, and the job's `counts`. Note the check, its
count and the time before changing anything.

## A. Before periods start

**Go-live, once.** Nothing opens and nothing is billed while `billing.settings.billing_from` is null or still
ahead, so tracking can run for months before billing does.
- First, real staff users, then disable the bootstrap one. Its id is public (`db/CONTRACT.md`), so nothing
  may run under it once money moves; the approval engine already never counts it.
  1. As the bootstrap actor, create one real `super`:
     `identity.user_create('00000000-0000-4000-8000-000000000001', 'staff', null, '<email>', '<name>', 'super')`.
     At most two supers may be active (`super_admin_cap`), and the bootstrap actor is one of them.
  2. As that super, disable the bootstrap actor:
     `identity.user_set_status('<super id>', '00000000-0000-4000-8000-000000000001', 'disabled')`. Nobody can
     disable themselves (`self_disable`), which is why step 1 comes first.
  3. Create the rest as that super: a second super if wanted, ops, finance, support. Each runbook's `A` and
     `p_actor` is then that person's own id. Any call with the bootstrap id now fails with `actor_disabled`.
  4. Do steps 1 to 3, and any password or TOTP reset, at least 72 hours before `billing_from`. A staff account
     counts as a person in a two-person rule only 72 hours after it was created, its role changed, it was
     reactivated, or someone else set its password or TOTP (`identity.staff_trusted`, SEC-42). Before that it gets
     `staff_untrusted` when it asks or approves, and each restart sends the `staff_trust_reset` security alert to
     the developer channel; check that one arrives for the accounts you create.
- Then advertise Rada's paybill, the number every billing SMS names. With none advertised, the issue and reminder
  jobs refuse their whole pass with `paybill_unset`, so nothing is invoiced or reminded.
  1. Add it: `core.collection_shortcode_add('<staff uuid>', '<paybill>', 'paybill', '<label>')`.
  2. Pay a small test amount into it from a real phone. Until a Safaricom confirmation has reached it, asking is
     refused (`shortcode_unproven`).
  3. Ask: `core.collection_shortcode_set_advertised('<staff uuid>', '<paybill>', true, <version>)`.
  4. A second trusted staff member approves:
     `core.collection_shortcode_advertise_approve('<their uuid>', '<paybill>', true, '<reason>', <version>)`.
     Alert 49 pages within 15 minutes; that is expected, so confirm it as in section O1.
- Then set `billing_from` only to the instant the user names, with `billing.billing_from_set('<staff uuid with platform_settings>',
  '<instant>', '<reason>', <version>)`. An instant in the past is refused (`from_invalid`).
- Until it passes, the same call moves it. Once it has passed it never moves (`billing_started`). To hold billing
  after that, stop the issue job (section D) and tell the user.
- Accounts open within 15 minutes of it. Under draft 3's answer to Q18, every tenant already tracking starts a
  fresh trial that day, so the first invoices come `trial_days` later. Preview them once the accounts are open
  (below): before go-live there is no account for the preview to read.

Preview the periods a change affects:
- after any change to a package's price, period or features;
- after any change to a tenant's price;
- before a day on which many periods start;
- otherwise, once a week for the coming week.

```sql
select * from billing.preview_next('<staff uuid with packages_view>', date '<from>', date '<to>', null, null, 100);
```
It lists the lines of each account whose next period starts in `[from, to)`, at most 31 days. Page on the last
row's start day and tenant. Check:
- Every tenant you expect is there.
- A tenant in its trial is free.
- A tenant suspended or closed at its period start gets a skip, not an invoice (section N).
- Each tenant's line count matches its vehicles. Links made or closed before the period starts still change it.
- The prices are the ones the change meant.

A running period's figures never change, so this check is the control. Section K covers what happens otherwise.
Also check that the `set_aside` and `link_unbilled` checks are 0, and that `RADA_WORKER_JOBS_OFF` names no billing
job.

## B. A period start

- **Nothing is decided before 00:15** (the settle window), so the invoice is issued on the first issue pass after
  that. A full page repeats at once.
- **The SMS** is queued with the invoice and waits for the end of quiet hours, 06:30.
- **The due date** counts from the period's start, whatever time the run happens. The overdue steps and the
  pause count from `clock_on`, the later of the due date and the issue day, so an invoice issued late still gives
  the owner the full grace.
- **By 06:00,** `undecided_after_0600` is 0 and so is `link_unbilled`. Together they mean every period that
  started today was decided, and every vehicle linked at its start has a line.
- **Spot-check** a tenant after any change from section A, with `billing.invoices_list` and
  `billing.invoice_get` against its preview row.

## C. A period not issued by 06:00 (`undecided_after_0600`), or issued late (`issued_past_due`)

1. **No `worker.job` line for `billing.job_issue_invoices`.** The worker is down (alert 8), or the job is switched
   off. Remove it from `RADA_WORKER_JOBS_OFF` and restart (`docs/runbooks/worker-backlog.md` section E).
2. **It fails on every pass.** The `error` code is on the line.
   - The page's transaction rolls back whole, so nothing is half-issued.
   - A code fault goes to db with the line.
   - `as_of_invalid` means the clock is wrong: check `timedatectl`.
3. **It runs, and the account is set aside** (`counts.set_aside`, the `set_aside` check): section E.
4. **It runs, and `decided` keeps coming back full.** It is catching up after downtime, one period per account per
   pass, oldest first. Let it finish. Only the invoice for the period running now sends "issued". The older ones
   are issued silently and listed in the app, and the reminders then cover everything due, so the owner gets one
   SMS, never a burst.

Once the cause is fixed, nothing more is needed. Every period is decided, and none twice (one per tenant and start
day). A late run never moves the due date, and the overdue steps and the pause count from `clock_on` (section B),
so no owner is paused for an invoice they had no time to pay. No extension is needed for that.

**`issued_past_due`** counts invoices issued in the last 7 days after their own due date. It is the trace of a late
run or a catch-up, which `clock_on` has already made safe, so it only notifies. Find the cause above. If it is
non-zero with no outage, `JOBS_OFF` or set-aside account to explain it, the issue job is late on its own: send db the
`worker.job` lines.

## D. Stopping and resuming a billing job

- **To stop a job,** add its name to `RADA_WORKER_JOBS_OFF` and restart (`worker-backlog.md` section E).
- **To resume,** remove it and restart. Nothing is done twice: periods are unique per tenant and start day,
  receipts per payment, and reminders move forward only.

| Off | Effect |
|---|---|
| `billing.job_issue_invoices` | No new invoices, and `undecided_after_0600` notifies the next morning. An SMS already queued still goes (there is no cancel). On resume it catches up as section C step 4 says, and `issued_past_due` notifies for a week |
| `billing.job_apply_receipts` | Paid money waits. Every pause due in that time waits too, because a pause waits for Rada's money (spec 4); `pause_blocked_1h` and `collection_unreceipted_5m` notify. Owners who paid stay paused: tell the user |
| `billing.job_invoice_reminders` | No reminders and no pauses; `action_overdue_1h` notifies. On resume, each account gets only its latest due step, never a burst |
| `billing.job_invariants` | Alerts 46 to 49 go blind, and alert 38 pages. Never switch it off |

## E. A row set aside (`set_aside`)

A job could not take one account (`issue_error`) or one payment (a `billing.intake_errors` row). The rest of the
page went on.
- **It retries by itself:** after an hour, then doubling to a day.
- **A set-aside payment comes first.** Until it has a receipt, it could be anyone's money, so every pause due after
  its time waits on it, platform-wide.

1. **List them:**
   ```sql
   select * from billing.set_aside_list('<staff uuid with customers_view>', null, null, 50);
   ```
   Each row shows the kind, the ref, its SQLSTATE, the hint, the attempts and the next retry. Page on the last
   row's kind and ref. The kinds are `account_issue` and `account_remind` (an account, one row per job) and
   `payment` (a collection payment).
2. **Fix the cause the hint names.** A code fault goes to db with the SQLSTATE, the hint and the ref.
   `paybill_unset` is not a row: it stops the issue or reminders pass whole, shows in the worker's `worker.job`
   line, and means "advertise a paybill" (section A). It shows as `undecided_after_0600` or `action_overdue_1h`.
3. **Retry now** with `billing.set_aside_clear('<staff uuid with customer_billing_edit>', '<kind>', '<ref>')`, or
   let it retry on schedule. Clearing either account kind clears both of that tenant's rows; the audit row's meta
   is `{kind, ref, cleared: [...]}`.

## F. A paid owner not credited

- **`collection_unreceipted_5m`.** A payment into Rada's paybill has had no receipt for 5 minutes. Either the
  receipt job is down or off (section D, `worker-backlog.md` section E), or the payment is set aside (section E).
- **`receipt_unverified_1h`** (only while `verify_mpesa` is on). Nothing has confirmed the payment for an hour, so
  it is not applied.
  - The cause is the Pull loop or Daraja: `docs/runbooks/daraja-outage.md`.
  - A receipt still unconfirmed 48 hours after payment is held as `unverified_failed` (section I).
  - Do not switch `verify_mpesa` off to clear it. The switch is the user's call through `platform_settings`, and
    while it is off the daily reconciliation (section L) is the only control on this money.
  - While it is off, verification decides nothing. A receipt left unverified from before the switch waits, so one
    flip never activates a forged receipt (0036). If it stays off for more than 48 hours, Pull can no longer reach
    those payments: when it is back on, they fail as `unverified_failed` with why `no_line` and go to staff
    verification (section I).
- **`pause_blocked_1h`.** A pause is due, but Rada's own money has not caught up past its instant.
  - Either a `daraja_billing` inbox row is still `new` or `parsed` (`worker-backlog.md`), or a payment has no
    settled receipt (above).
  - The pause waits, so no owner is paused wrongly. Once intake is fixed, the next reminders pass applies it.

## G. Billing figures broken (alert 46)

An invoice's paid or net figure disagrees with its rows, a receipt is spent beyond its amount, on another tenant's
invoice or while it is not active (`allocation_misplaced`), a cut period's credit notes differ from the floor over
its lines (`cut_credit_mismatch`), or a tenant's periods leave a gap or overlap. Treat it as an incident, as in
`docs/runbooks/money-invariant.md`.
1. **Stop the money jobs** (section D): `billing.job_issue_invoices`, `billing.job_apply_receipts` and
   `billing.job_invoice_reminders`. Keep `billing.job_invariants` on.
   - Nothing should act on figures that are wrong: a reminder would quote them and a pause would apply on them.
   - An overlap would bill the same days twice.
2. **Hand it to db the same hour,** with the check, its count and when it began. db finds the rows; the gauge
   counts but does not name them.
3. **Tell the user the same day.** Owners who paid stay paused while the receipt job is stopped.
4. **Resume** once db's fix has landed and the check is 0. Then tell any owner who acted on a wrong figure.

## H. Reminders behind, and a vehicle not billed

- **`action_overdue_1h`.** An account's next reminder or pause is more than an hour late.
  - The cause is the reminders job (down, off or failing: section D, `worker-backlog.md` section E), or the
    account is set aside (section E).
  - Restarting is safe: each account sends only its latest due step.
- **`link_unbilled`.** A vehicle linked at the start of a decided, billable period has no line on its invoice.
  - This is a bug. Hand it to db with the tenant and the period.
  - Leave the jobs running, because the other invoices are right.
  - Under-billing cannot be corrected afterwards (no debit notes, spec 12). Tell the user the amount.

## I. Held receipts, misdirected and refunded money (`receipt_held_1d`)

1. **List them:** `select * from billing.receipts_held_list('<staff uuid with customers_view>', null, 50);`. The
   payer is masked.
2. **Handle each by reason:**
   - **`reference_invalid`.** The account number typed fails the check digit or names no account.
     - Assign it only on evidence: the owner's M-Pesa SMS, with the same TransID and amount.
     - A near-match account number is never evidence.
     - The paused owner's SMS tells them to call, which is usually how the evidence arrives.
   - **`wrong_door`, or a passenger's fare paid to Rada's paybill.** Never credit it to a tenant or a trip.
     - Reverse it to the payer in the M-Pesa portal within 7 days of the payment. Rada bears Safaricom's charge
       (A3).
     - Then record it with `billing.refund_record(p_actor, p_receipt, p_amount_cents, p_mpesa_reference)`.
   - **`time_out_of_bound`** (TransTime more than 7 days from arrival). Find the TransID on the paybill statement.
     If it is there with the same amount, assign it.
   - **`unverified_failed`.** Do not assign it. The receipt keeps why Pull failed it (`unverified_why`, 0036).
     Until `receipts_held_list` shows the why, read it from the audit event `billing.receipt_unverified_failed`,
     which carries the receipt, the TransID and `why`:
     - **`mismatch`:** the statement shows the TransID with a different amount or paybill. The callback disagreed
       with Safaricom. Keep the evidence, tell the user the same day, and follow `docs/security/detection.md`.
     - **`reference`:** the same money, but the statement's account text names a different account. It pages as
       `payment_reference_mismatch`, a forged or tampered callback, so follow `docs/security/detection.md`. The
       money follows Safaricom's record: staff verification may only move it to the account the statement names,
       which the procedure resolves itself, never staff. If that text names no account, it stays held, and a refund
       is the last resort.
     - **`conflict`:** two pulls disagree about the line (section L3).
     - **`not_a_payment`:** the line is of a type that never pays Rada. Tell adapters, who keep the list of paying
       types.
     - **`no_line`:** nothing on the statement within 48 hours. That includes a payment from before
       `verify_mpesa` was off for more than 48 hours, and a `time_out_of_bound` receipt assigned after Pull's
       reach. Find the TransID on the portal statement. If it is there with the same amount and paybill, staff
       verification by two people applies it, with the portal reference as the reason. If it is not there, treat
       it as forged, as for `mismatch`.
     - Staff verification takes only `no_line` and `reference`, and always needs a second person.
3. **Assign** with `billing.receipt_assign(p_actor, p_receipt, p_tenant, p_version)`, under the approval rule.
4. **A receipt on a valid but wrong account** (an owner with two companies, a payer copying a friend's SMS): use
   `billing.receipt_reassign(p_actor, p_receipt, p_tenant, p_reason, p_version)`.
   - The first tenant's invoices reopen, and a pause can return at its next reminders pass.
   - Tell that owner before you reassign.
5. **An overpaid tenant's credit** is refunded like a fare: in the portal, then `billing.refund_record`. A refund
   may be partial, and it never exceeds what is unallocated.

## J. Approvals waiting (`approval_pending_1d`)

Some movements wait for a second staff member: cash and bank receipts, recorded collections, assignments,
reassignments and refunds. They wait when the requester's movements for that tenant that Nairobi day, summed, pass
the bound (KSh 2,500). Splitting a movement does not help. Credit notes never wait (Q15).

1. **List them:** `select * from billing.approvals_list('<staff uuid>', null, 50);`.
2. **The second person decides.** They read the reason and the evidence, then call
   `billing.approval_decide(p_actor, p_approval, true|false, p_reason)`.
   - The requester cannot decide their own (`same_approver`), and an account in its first 72 hours cannot decide
     at all (`staff_untrusted`, section A).
   - If the subject changed meanwhile, the request ends `stale` with the reason, and nothing moves. Ask again.
   - With one staff member, every movement above the bound waits. That is on purpose.
3. **The requester may take it back** with `billing.approval_withdraw(p_actor, p_approval, p_reason, p_version)`.
4. **Rules.** `billing.approval_rules_list('<staff uuid>')` shows each action's rule in force and any lowering
   waiting to take effect. A lowering is itself approved by a second person and waits out its delay, so read the
   waiting one whenever this alert fires: a lowering nobody expected is handled as in M's step 3.
5. **A lone holder.** While only one active staff member holds an action's permission, changing its rule is
   refused (`approvers_unavailable`). The way out is a rule row written by a reviewed migration, and it is the
   user's call (SEC-26).
6. **Never create a second staff account to approve your own movement.**

## K. A wrong invoice

Invoices are never edited and never issued twice: there is one per tenant and period.
- **Overcharged** (a price too high, a vehicle that should not be on it): issue
  `billing.credit_note_create(p_actor, p_invoice, p_amount_cents, p_reason)` for the difference.
  - One finance staff member may issue it alone (Q15). It is audited, and above the bound `credit_notes_over_bound_1d`
    counts it (section M).
  - It cannot be undone, and no second person checks it, so check the amount twice.
- **Undercharged:** there are no debit notes.
  - Set the right price for the tenant's next period.
  - Tell the user the shortfall.
- **A price wrong for many tenants.** A running period's figures cannot change, so stopping the run does not
  help. Let it finish, then credit each invoice.
- **A due date too early:** `billing.invoice_extend` (later dates only). It can lift a pause.

## L. The daily reconciliation, and the statement checks

### L1. Every morning (`mpesa_unreconciled_48h`)

While `verify_mpesa` is off, this is the only check that money credited to tenants really reached Rada's paybill.
Do it for the previous day and any day still open. The day is the Nairobi calendar date, 00:00 to 24:00, not the
03:00 operating day.
1. **Get the statement side.**
   - Until path P lands, export the paybill statement from the M-Pesa organisation portal for 00:00 to 23:59:59
     Nairobi on that day, completed C2B receipts only.
   - With path P (0036), read Rada's stored lines, every page, keyed on the last row's TransID:
     ```sql
     select * from billing.statement_lines_for_day('<staff uuid with customer_billing_edit>', date '<day>', null, 500);
     ```
2. **Read Rada's side.** Read every page:
   ```sql
   select * from billing.mpesa_receipts_for_day('<staff uuid with customer_billing_edit>', date '<day>', null, 500);
   ```
   Each row gives the TransID, amount, TransTime, the receipt's state, the account and the masked payer. Page on
   the last row's TransID.
3. **Compare** every TransID, not only the totals:
   - **In the statement, not in Rada.** The confirmation never arrived. See L2.
   - **In Rada, not in the statement,** or with a different amount. A receipt was credited for money that never
     arrived: a forged or replayed callback, or a reversal.
     - Keep the evidence.
     - Mark the payment with `payments.mark_reversed`. The receipt job unwinds the receipt, and the pause can
       return.
     - Tell the user the same day and follow `docs/security/detection.md`.
4. **Record the day,** differences included:
   ```sql
   select * from billing.reconciliation_record('<staff uuid with customer_billing_edit>', date '<day>', <statement receipts>, <statement cents>, '<note>');
   ```
   It computes Rada's side itself and returns both sides and the difference. The note names every TransID that
   differed and what was done.

### L2. A missed confirmation (`statement_unmatched_1h`, or found in L1)

The money is on the statement, but Rada never heard of it, so its owner is not credited and will be paused. With
path P, the check counts each paying line pulled more than an hour ago with no collection payment of its TransID.
That includes a confirmation the adapter refused, because its money reached the paybill uncredited. The count clears
by itself when the confirmation arrives late.
1. Check the payment feed first (`daraja-outage.md`). A feed that is down will have missed others.
2. Find the line: with path P, `billing.statement_lines_for_day` (L1). The rows with `pays` true and no
   `payment_id` are the ones the check counts. Record the payment from the statement line:
   ```sql
   select billing.collection_record('<staff uuid with customer_billing_edit>', '<shortcode>', '<TransID>', <cents>, timestamptz '<TransTime>', '<account ref as paid>', '<reason>');
   ```
   - It creates the payment itself, so a confirmation that arrives later is a duplicate, never a second credit.
   - It goes under the approval rule (section J).
   - **Type the account text exactly as the statement shows it.** Spacing and case do not matter. Do not correct
     a payer's typo to the account you believe was meant. Verification compares your text with the statement's,
     so different text holds the receipt as `unverified_failed` with why `reference`, and pages as a possible
     forgery (`payment_reference_mismatch`). A payer's wrong account number is section I's `reference_invalid`.
   - While `verify_mpesa` is on, the receipt waits for verification. The job finds the stored line on its next pass,
     within 5 minutes.
   - The adapter refuses a confirmation above KSh 500,000, so such a payment always shows here. Record it the same
     way. Above the approval bound (section J), it waits for a second person. While `verify_mpesa` is off, once
     approved it is active at once as `off`, and `receipt_off_over_ceiling_1h` notifies through alert 47 (the
     `_7d` row shows the week on the dashboard). Check each one against the portal statement the same day.

### L3. A statement line in conflict (`statement_conflict`, path P)

A later pull returned a line that disagrees with the one stored for the same TransID. The stored line is never
overwritten, and a conflict can never be resolved in the data. So the check counts conflicts from the last 7 days,
and each one leaves the count 7 days after it happened, whether or not anyone acted. Act on the alert, not on the
count going back to 0.
1. Compare both with the portal statement. Tell db and adapters, with the TransID and both lines.
2. If a receipt was verified on the stored line and the portal disagrees with it, handle it as "in Rada, not in
   the statement" in L1.
3. A receipt still unverified when its line conflicts is held as `unverified_failed` with why `conflict`. Staff
   verification never takes it. It leaves the hold only through db's and adapters' fix, or a refund under the
   approval rules as the last resort.

### L4. Two confirmations of one TransID disagree (`collection_duplicate_mismatch`)

A payment into Rada's paybill has a second accepted confirmation with the same TransID whose amount or paybill
differs. One of the two is wrong, and a forged one looks exactly like this. The count stays while the payment's
receipt is missing, pending, unverified or held, and otherwise for 7 days after the second confirmation arrived.
1. Find the TransID on the portal statement. The statement decides which confirmation is true; never the owner's
   word, and never the newer one.
2. If the receipt was credited on the confirmation the statement disagrees with, handle it as "in Rada, not in the
   statement" in L1.
3. Tell adapters and db the same day, with the TransID and both bodies: a confirmation that differs from its own
   payment means the callback door let it in.

### L5. The statement pull stalled (`statement_pull_late_30m`, alert 50)

While `verify_mpesa` is on, every M-Pesa receipt waits until the worker's Pull loop has pulled its paybill's
statement and found its line. The check counts each paybill that `billing.pull_window` lists whose pulled-through
mark is more than 30 minutes old, never counting from earlier than verification was last switched back on.
- Nothing is lost while it fails. The next range starts from the mark less 10 minutes, and from up to 47 h 50 m
  back, inside Pull's 48 hours.
- Meanwhile every owner who pays by M-Pesa stays unverified, so a paused owner stays paused, and
  `receipt_unverified_1h` follows within the hour.

1. **Is the worker up?** If alert 35 or 36 is firing too, start with `docs/runbooks/worker-backlog.md` section E.
2. **How far behind, per paybill:**
   ```sql
   select shortcode, start_at, now() - start_at as behind from billing.pull_window();
   ```
   Run it as the worker, as above. It only reads, and lists every paybill being pulled.
   - A range starts at the mark less 10 minutes, so on a paybill that is pulling, `behind` is about 10 to 15
     minutes.
   - It starts earlier when a receipt older than the mark is still waiting. So `behind` over 40 minutes means
     either a stall or a receipt that has waited long, and step 3's log tells which.
   - No rows means verification is off, and then the check reads 0.
3. **Why it does not pull:** read the worker's log for the Pull loop's errors over the last hour. The adapter's
   errors are in `docs/integrations/daraja.md`, "Error mapping".
   ```
   journalctl -u rada-worker --since -1h --no-pager -o cat | jq -c 'select(((.event // "") | test("^billing\\.pull_")) or .job == "billing.verify_pull")' | tail -30
   ```
   Each event carries the paybill's `shortcode`:
   - `billing.pull_failed`: a pull raised; its error code says which of the cases below. WARNING when transient,
     ERROR otherwise.
   - `billing.pull_truncated` (WARNING): a run's 30 s ran out before the range was pulled whole, or one of its
     pages went 15 s unanswered. The range is pulled again on the next run, after the paybills that were quicker,
     and a paybill this run never reached goes first, so the paybills take turns and one slow paybill cannot starve
     the rest. A paybill whose page went unanswered, or whose pull failed, goes after all the others on the next run,
     unless that run never asked it, so a hung paybill cannot take the first seconds of every run, and one that
     needs the whole 30 s cannot keep it from being asked again. Only a run of these for one
     paybill is a stall: its backlog needs more than 30 s on its own, or its pages keep going unanswered, which is
     Safaricom's side.
   - `billing.pull_lines` (WARNING): Rada refused or found conflicting lines on a page.
   - The `worker.job` line of `billing.verify_pull` counts each run: ranges, pulled, cut_short, pull_failed,
     pages, stored, seen, conflicting, refused, verified, failed, set_aside.
   - `PaymentTemporary` (a lost answer, or Safaricom's 500, 502, 504 or deadline): Safaricom's side. The loop asks
     again every 5 minutes. If the C2B feed is late too, follow `docs/runbooks/daraja-outage.md`. Nothing on
     Rada's side fixes it; note the times.
   - `PaymentPermanent` (`pull_rejected`, `invalid_shortcode`, `invalid_nominated_number`, a refused
     registration): Rada's credentials or the paybill's Pull registration. Fix them in `/etc/rada/env` as
     `daraja.md` "Pull Transactions" says, then restart the worker. A paybill newly listed for collections must
     be registered for Pull before it is listed.
   - `lines_invalid` (RD400 from `billing.statement_record`): Rada refuses a page. The loop never marks the range
     stored, so it repeats every time. Tell adapters and db at once, with the paybill and the range.
4. **If Pull stays down for hours,** whether to switch verification off is the user's decision, with finance.
   Switching it off makes every waiting receipt active as `off`, and the daily reconciliation (L1) becomes the
   only control. The switch is `billing.verify_mpesa_set`, made by staff with `platform_settings`, and it is
   audited with the reason. Switching back on starts the check's 30 minutes again.
5. **Never call `billing.statement_pulled` by hand to move a mark.** It would hide the stall and skip the lines
   that a missed confirmation needs (L2). Never switch verification off only to silence the page.

The check reads 0 at the next `billing.job_invariants` run after the pull catches up. `receipt_unverified_1h` then
clears as `billing.verify_pull` verifies the waiting receipts.

## M. A staff member's solo movements above the bound (`solo_over_bound_1d`, `solo_over_bound_7d`)

The money movements one staff member applied with no other approver sum above the approval bound for one tenant on
one Nairobi day (`_1d`, today or yesterday), or above four times it across all tenants over 7 days (`_7d`). One
person may make them, so this check is the only one watching, and they cannot be undone.
1. Read the audit rows for that staff member's movements in the window: the tenants, the amounts and the reasons.
2. Ask that person. If the reasons hold, write down why in the incident note, and you are done.
3. If they did not issue them, treat the account as taken over.
   - Follow `docs/runbooks/sim-swap-takeover.md`.
   - End the account's sessions.
   - Tell the user the same day.
   - The credits stay given. Section K's undercharge rule applies to what was lost.

## N. A suspension and the return (Q16)

- **A tenant suspended or closed at its period start** gets a skip, not an invoice. The skip lasts until the first
  midnight at which the tenant is active again, and the next period starts there, as a new anchor. The suspended
  days are never invoiced.
- **Arrears for the period before a skip are not billed.** A suspension and reactivation around a period start
  therefore costs Rada that period's arrears.
- **`skip_short_2d`** counts a skip of at most 2 days, ended in the last 7 days, after a billable period. Read the
  audit row of the suspension and the reactivation, and ask the staff member who made them why. If there is no
  reason, the arrears were dropped on purpose: tell the user.
- **Never suspend a tenant to pause its billing.** Suspension is a staff decision about the customer, made with a
  reason. To give an owner more time, use `billing.invoice_extend`; to forgive an amount, use a credit note.

## O. Levers with only an alert

Some staff changes need one person and cannot be refused at the time, so the alert is their only control (the
user's decisions on SEC-39 and SEC-41). Each has a `_1h` check that alerts and a `_7d` check for the dashboard. A
7-day count stays flat when a new change lands as an old one leaves its window, so act on the alert, not on the
`_7d` row.

### O1. The billing paybill changed (`paybill_advertised_1h`, alert 49)

The paybill that every billing SMS names was advertised or withdrawn in the last hour. Advertising needs a second
person (`core.collection_shortcode_advertise_approve`), but two taken-over accounts, or one person misled, send
every owner's money to a number that is not Rada's.
1. Read the `core.collection_shortcode_advertised` audit events of the last hour: the paybill, advertised or
   withdrawn, who asked and who approved.
2. Ring both people, on numbers you already hold, not ones in the request. Check the paybill is Rada's on the M-Pesa
   organisation portal.
3. If either did not make the change, or the paybill is not Rada's:
   - Withdraw it at once with `core.collection_shortcode_set_advertised(..., false, ...)`. Withdrawing is one
     person's act and never harmful: with no paybill advertised, issuing and reminders stop with `paybill_unset`, so
     no SMS names a wrong number (alert 37 then notifies; expected).
   - Treat both accounts as taken over: `docs/runbooks/sim-swap-takeover.md`, end their sessions.
   - Tell the user now. List the billing SMS sent since the change and send those owners the right number.
   - Advertise Rada's paybill again with two people who are not those two.
4. A withdrawal alone (no new paybill advertised) needs only step 2's call; billing waits on `paybill_unset` until
   one is advertised.

### O2. A price, due date, terms or package key changed (`price_below_terms_1h`, `invoice_extended_1h`, `terms_lowered_1h`, `features_added_1h`, alert 47)

In the last hour a tenant's price was set below its package's terms, an invoice's due date was moved later, a
package's terms were lowered, or a key was added to a package (which lowers that key's price for every tenant on
it).
1. Read the audit row behind it: who, what, for which tenant or package, and the reason.
2. Ask that person. If the reason holds, write it in the incident note, and you are done.
3. If they did not make it, follow M's step 3 and undo the change under the approval rules (a price or terms set
   back, a key removed); a moved due date stays, and section K's undercharge rule applies to what was lost.

## What must never be done

- **Never `update` or `delete` billing, payment or audit rows.** No path exists, and the API role used here cannot.
- **Never record an M-Pesa payment as cash or bank.** When its confirmation arrives later, the owner is credited
  twice. Use `billing.collection_record` (L2).
- **Never assign a held receipt by a near-match account number,** or on a word without the TransID.
- **Never use a credit note to make figures add up** (section G). It hides the evidence and cannot be undone.
- **Never switch off `billing.job_invariants`.** Never switch `verify_mpesa` off without the user.
- **Never call a job by hand.** Restart the worker instead, so every run is logged and measured.
- **Never set `billing_from` to an instant the user has not named.** Once it passes it cannot move.

## Verification

- Alerts 46 to 49 are quiet, and `rada_billing_invariant_failing` is 0 for every check, except a `_7d` row whose
  change was confirmed in section O (it leaves the count 7 days after the change).
- Each billing job's latest `worker.job` line is `result: ok`.
- After a change from section A, the section B spot-check holds.

## Follow-up

- **Regression tests.** Every real alert 46 gets a pgTAP case that reproduces it before the fix ships.
- **Owners told.** Every owner who saw a wrong amount or a wrong pause is told, with the window.
- **Staff screens.** At integration, the staff screens replace the psql calls here. Their routes must serve every
  step in this runbook.
