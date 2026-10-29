# Detection catalogue

Owner: track C. Rules live in `rada/security/detect.py` as pure functions over typed events; each rule has an
input event, a threshold, a sink and a test in `tests/security/test_detect.py`. Alerts are emitted through the
`AlertSink` port; the production sink calls `core.security_alert`, which appends a `security.alert` event to
the outbox for the worker to route to the developer channel (SMS plus Telegram per plan 6.8). Thresholds are
constants at the top of the module so an ADR change is one diff.

## 1. Events the application must emit

Structured log events (JSON, one line) and, where noted, detector inputs. Never a phone number, plate, body
or token; phones appear as `phone_last3`.

| Event | Fields | Emitted by |
|---|---|---|
| `auth` | `kind` (otp_issue, otp_verify, staff_password, staff_totp, refresh, step_up, lockout), `outcome`, `user_id`, `phone_last3` or `email_hash`, `ip`, `user_agent`, `country` (when known), `at` | identity service |
| `request` | `request_id`, `user_id`, `kind`, `tenant_id`, `route` (template), `method`, `status`, `object_id`, `ip`, `at` | API middleware for every 401, 403, 404, 429 and every 2xx on object routes |
| `payment` | `trans_id`, `shortcode`, `source_ip_allowed`, `secret_ok`, `at` | webhook guard and payment inbox |
| `match` | `tenant_id`, `day`, `matched`, `unmatched`, `assigned` | payment matcher job |
| `sms` | `tenant_id`, `channel`, `count`, `cost_cents`, `hour` | notification outbox |
| `action` | `user_id`, `kind`, `count_hour` | budget counter |

## 2. Rules

| Id | Rule | Input | Threshold | Severity | Sink |
|---|---|---|---|---|---|
| D1 | Brute force on one principal | `auth` failures for the same `user_id` or phone | 10 in 10 minutes | high | alert, and the OTP lock already applies |
| D2 | Spraying from one source | `auth` failures from one `ip` | 10 distinct principals in 30 minutes with at most 3 attempts each | critical | alert; escalation sets the ip to `high` |
| D3 | New country for a principal | successful `auth` with `country` | country differs from every success in the last 30 days (needs the country header from ops) | high | alert, new-device notice to the user |
| D4 | Enumeration | `request` events from one principal on one route template | 15 distinct `object_id` in 5 minutes, or 50 percent 404 over 20 requests, or numeric ids mostly sequential | high | alert; escalation sets the principal to `high` |
| D5 | Endpoint fan-out | `request` events from one ip or principal | 20 distinct route templates in 5 minutes with 30 percent 4xx | medium | alert |
| D6 | Duplicate `TransID` | `payment` events | the same `trans_id` seen twice within one operating day, or any callback with `secret_ok` false or `source_ip_allowed` false | critical when forged, medium when duplicate | alert |
| D7 | Unmatched-ratio spike | `match` per tenant per day | unmatched over total above 3 times the 7-day median and above 0.3 with at least 20 payments | medium | alert, feed-health note |
| D8 | SMS volume anomaly | `sms` per hour | count above 10 times the 7-day median for that hour and above 50 | critical | alert and pause (the notification outbox reads the pause flag) |
| D9 | Action-rate baseline | `action` per principal per hour | above 5 times the principal 7-day hourly p95 and above 100 | high | alert |
| D10 | Refresh reuse | `auth` kind refresh with outcome reused | 1 | high | alert (emitted by the session store) |
| D11 | Budget at 80 percent | `action` per principal per day | 0.8 times the budget, once per day | medium | alert |

### Raised by the database

These call `core.security_alert` from a procedure, so they reach the same `security.alert` event and channel. Find
them with `select at, meta from audit.log where what = 'security.alert' and meta ->> 'rule' = '<rule>'`. The
payload names the receipt, TransID and paybill, never the payer's text.

| Rule | Raised by | When | Severity | Payload |
|---|---|---|---|---|
| `payment_reference_mismatch` | `billing.job_verify_receipts` (0036) | a receipt from a confirmation names another account than the statement line of its TransID | high | `receipt`, `trans_id`, `shortcode` |
| `collection_reference_mismatch` | `billing.job_verify_receipts` (0036) | the same, for a receipt staff entered (`source = 'manual'`, `billing.collection_record`) | medium; high on a second by the same `recorded_by` within 24 hours | `receipt`, `trans_id`, `shortcode`, `recorded_by` |

## 3. Response playbook (short)

- D1, D2, D4, D5: look at the `request` log for the principal or ip, confirm, revoke sessions
  (`DELETE /sessions` as staff with `staff_manage`), raise the escalation level manually if needed.
- D3, D10: contact the owner on the old number, revoke all, review audit rows for money changes.
- D6: compare the inbox row with Safaricom `TransactionStatus`; rotate the shortcode secret if forged.
- D7: check feed lag before alarming the tenant; if genuine, open the unmatched queue with the owner.
- D8: outbox is paused; find the rule that fired, fix, resume with `radactl alerts resume`.
- D9, D11: look at the action log; if a client bug, budget stays; if abuse, revoke and raise a support grant
  review.
- `payment_reference_mismatch`: a forged or tampered confirmation got past the webhook guard. Compare the receipt
  with the portal statement, read the guard's `payment` events for that TransID, rotate the billing callback secret,
  and tell adapters. The receipt is held (`unverified_failed`, why `reference`) and staff verification never takes
  it (`docs/runbooks/billing-runs.md` section I).
- `collection_reference_mismatch`: usually a typo, so do not rotate anything. Read the entry against the portal
  statement and ask the recorder what they typed and from which evidence; the held receipt follows
  `billing-runs.md` section I. A second one by the same `recorded_by` within 24 hours is high: treat that staff
  account as taken over (`docs/runbooks/sim-swap-takeover.md`), end its sessions, and let two other people decide
  on its held receipts.

## 4. Tests

Every rule has a positive and a negative case in `tests/security/test_detect.py`, driven by synthetic event
streams with explicit timestamps; no wall clock in tests.
