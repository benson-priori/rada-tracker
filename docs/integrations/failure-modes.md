# Failure modes per dependency

What each adapter raises when its dependency misbehaves, what the caller does about it, and what an operator
sees. Provider status-code tables stay in the provider notes ([Africa's Talking](africastalking.md),
[Daraja](daraja.md#error-mapping), [Nominatim and Google](nominatim.md)); this page is the caller's and the
operator's view. Outcome classes are ADR-0015's: `Temporary` (did not happen, may succeed later), `Permanent`
(will never succeed as given), `Indeterminate` (may have happened: never resend, reconcile).

Bounds that hold for every HTTP adapter, asserted by `tests/adapters/test_hardening.py` on what `select`
composes: connect 2 s, read 10 s, no redirects, no proxy from the environment, and an overall 15 s deadline
per attempt (httpx's read timeout is per read, so a trickled body could otherwise run on); at most 3 attempts
with backoff capped at 2 s and a provider `Retry-After` honoured up to 5 s, so one logical call ends within
55 s, well inside the worker's 120 s claim lease. A `Retry-After` given as an HTTP date is read against the
response's own `Date`.

A 500, 502 or 504 to a `POST` is `Indeterminate` for every provider: a gateway can time out upstream after the
provider acted, so the request may have taken effect. 408, 425, 429 and 503 mean it did not, and are `Temporary`.

## Africa's Talking (SMS)

| Failure | Adapter raises | Caller does | Operator sees |
|---|---|---|---|
| Connection refused, DNS failure, 503, 429 | `SmsTemporary` (retried inside, up to 3 attempts) | outbox `retry` with `retry_after` | the stable code on the notification row |
| Read timeout after the request was sent, the 15 s attempt deadline, or a 500, 502 or 504 to the send | `SmsIndeterminate` (counted as spent at the estimate) | outbox `unknown`, never resent. No delivery report can settle it: the provider's message id was in the response that was lost, so nothing matches | `unknown` notifications; reconcile from the provider's message log |
| A reported cost above 3 times the estimate | nothing; settled at 3 times the estimate | nothing | log event `sms_cost_anomaly` with both values |
| Account balance empty | `SmsTemporary(insufficient_balance, retry_after=3600)` | outbox `parked` until it wakes (platform condition, no attempt counted) | parked rows with that code; top up the account |
| Bad API key or username (401) | `SmsPermanent` | `failed`; every send fails the same way | `radactl adapters check` fails at start-up |
| Status code we have never seen | `SmsIndeterminate(unknown_provider_status)` | `unknown`, never resent | the code in `detail`; add it to the table in `sms/africastalking.py` |
| Delivery report with an unknown state | report state `unknown`, never raised | nothing | the notification stays unconfirmed |
| Delivery report with an id outside `[A-Za-z0-9_.:-]{1,100}`, or AT's `None` | `SmsPermanent(bad_delivery_report)` | `DeliveryReports.receive` returns `Receipt("bad_report")`: answer 2xx and store nothing (a retry carries the same id) | log event `alerts.delivery_report_refused` with the code |
| Delivery report the database refuses (`RD400 report_invalid`; cannot happen while the port and the procedure share one grammar, which a test pins) | nothing | the same: `bad_report`, 2xx, nothing stored | the same event, code `report_invalid` |
| Database down or slow while a report is kept | `DbUnavailable` from `receive` | the API answers 5xx, so the provider may post it again; if it does not, that message has no delivery state (the send is unaffected) | the API's error log |
| Delivery report for an id no notification holds (an OTP, or a report that beat its mark) | nothing | kept unmatched; a mark that lands later finds it, and `alerts.job_prune` drops it after 7 days if none does | `notification_id` null in `alerts.delivery_report` |
| Delivery report with a failure reason we have never seen | `failure_reason` `unknown_reason`, counted in `unknown_reasons`; the provider's text is never kept | nothing | the count; add the name to the table in `sms/africastalking.py` |
| Accepted send whose message id is outside the grammar | nothing; `accepted` with `provider_id ""` | `sent` with no ref (the sender passes none) | the notification never gets a delivery state |
| Accepted send whose id another notification already holds (a provider fault) | nothing | `sent` with no ref; the database sets `last_error` `provider_ref_taken` | the code on the notification |
| Delivery report on a wrong path secret | `verify_origin` is False | uniform 404 from `webhook_guard`; `receive` checks again and raises `NotFound`, so a route mounted without the guard stores nothing | security log event; `alerts.delivery_origin_rejected` |

## SMS budget (Postgres, `PgCostMeter` over `alerts.sms_budget_*`)

| Failure | Meter raises | Caller does | Operator sees |
|---|---|---|---|
| Day's budget or message cap spent | `BudgetExceeded` (`refusal` `budget` or `message_cap`, `retry_after` to 03:00 Nairobi) | outbox `parked` until it wakes; OTP path raises `security.alert` | `alerts.sms_budget_status`; raise it with `alerts.sms_budget_set` |
| A notice past its share (default 70 %, settable from 10 to 90 %) of the budget or the message cap, measured on notices' own use: the day's total less OTP, so spend settled with no reservation counts as notices | `BudgetExceeded(refusal=notice_share)` | notice `parked`; OTP still sends | same; the share protects logins during an alert storm, and an OTP burst never blocks notices while money remains |
| An OTP past its share (80 %, settable from 50 to 90 %, the user's decision of 2026-10-23) of the budget or the message cap, measured on OTP's own spend and open reservations; spend with no reservation never counts here | `BudgetExceeded(refusal=otp_share)`, only after `budget` and `message_cap` pass | the code is not sent and the OTP path raises `security.alert`; notices still send | OTP's share of the day in `alerts.sms_budget_status` (`otp_spent_cents`, `otp_messages`); raise the share with `alerts.sms_budget_set` during an incident |
| The worker asks for an OTP reservation (a composition bug) | `MeterUnavailable` (`grant_missing`): `rada_worker` holds only `alerts.sms_budget_reserve_notice` | nothing is sent | the gateway's health and the error code |
| Database down, grant missing, or no answer in 3 s on reserve | `MeterUnavailable` (`Temporary`, `retry_after` 30 s) | nothing is sent: the meter fails closed | the gateway's `healthcheck()` is unhealthy with the meter's code |
| The same on settle, after the provider answered, or any unexpected failure of the meter | nothing; logged as `sms_budget_settle_failed` with the code or the exception's type | the provider's real result is returned | the log event; the open reservation is settled `indeterminate` (counted as spent) by `alerts.job_release_stale_sms_reservations` after 15 minutes, once the worker runs that job (not scheduled yet; app's worker, F7 of the 2026-10-23 review); until then it stays reserved until 03:00 |
| A process dies between reserve and settle | nothing | nothing | same job, same outcome: over-counted, never under-counted |
| A gateway that can spend money composed without a durable meter, in any environment | `AdapterConfigError(meterless_gateway or memory_meter)` at start-up | the process does not start | the start-up error |

## Safaricom Daraja (M-Pesa C2B)

| Failure | Adapter raises | Caller does | Operator sees |
|---|---|---|---|
| Token or status call fails to connect, 5xx, 429 | `PaymentTemporary` | retry later | the stable code in the error |
| Lost response to a `POST` (register, status) | `PaymentIndeterminate` | do not repeat blindly; check the portal | the code in the log |
| Wrong consumer key or secret | `PaymentPermanent(bad_credentials)` | stop | `radactl adapters check` fails |
| Safaricom's firewall (Imperva) answers 403 with an HTML page; seen twice in the sandbox on 2026-10-23, each time on a URL registration minutes after one that had been answered 200; a registration about 13 minutes after the last block went through | `PaymentPermanent(provider_rejected)` with `{"status": 403}`; the page, which echoes our public IP, never enters the error | do not loop; retry by hand after a pause | the 403 in `detail` |
| Callback from an address outside the allowlist | `verify_origin` is False | uniform 404; the raw body is already in the inbox | the 404s at the guard; Safaricom's ranges change without notice, so review the allowlist quarterly ([daraja.md](daraja.md#origin-verification)) |
| Malformed amount, TransID, time or shortcode | `PaymentPermanent(invalid_*)` from `parse` | `payments.inbox_mark_unparseable` with the code; the row stays | the hourly invariant counts unparseable rows |
| Body shortcode differs from the path shortcode | detected by the caller after `parse` | `payments.inbox_mark_mismatch` | flagged to the developer, not the customer |

## Nominatim and Google (geocoder)

| Failure | Adapter raises | Caller does | Operator sees |
|---|---|---|---|
| Nominatim container down, timeout, 5xx | `GeocoderTemporary` (retried inside) | trip keeps the coordinates; geocode later | canary step on the container |
| Our own rate limit (1 per second) would wait more than 10 s | `GeocoderTemporary(rate_limited)` | geocode later | `rate_limited` in the error |
| Google key refused or request invalid | `GeocoderPermanent(provider_rejected)`; the key never reaches a traceback | stop using Google | `radactl adapters check` fails |
| Google quota exhausted | `GeocoderTemporary` | geocode later | the provider status in `detail` |
| No name at the point | `Place("", "unknown", source)`, cached for 1 hour only | show the coordinates | nothing |
| Nominatim answers 404 (a misrouted URL, not "no name") | `GeocoderPermanent(http_404)`, never cached | geocode later | the code in the error |
| Hostile or oversized name in map data | cleaned on construction (no control, format or line-break characters, 80-character cap) | nothing | nothing |
| A name carrying a phone number (7 or more digits) or a link | dropped whole on construction: the place reads as unknown | show the coordinates | nothing; a name cached before 2026-10-23 stays until its TTL ends or staff purge it (`PgPlaceStore.purge_name`) |
| Many trips end in one cell at once | one provider lookup, shared by every caller | nothing | `merged` on `CachedGeocoder` |

## Place cache (Postgres, `PgPlaceStore` over `fleet.place_cache_*`)

| Failure | Store raises | Caller does | Operator sees |
|---|---|---|---|
| Database down, grant missing, or no answer in 2 s | `PlaceStoreUnavailable` | the cached geocoder asks the provider instead; geocoding never fails because of the cache | log event `place_store_unavailable` with `op` and `code`; the geocoder's health stays ok with "serving uncached" in its detail |
| Two workers geocode one cell at once | nothing | both write; the last write wins | nothing |
| A bad name is cached | nothing | staff run `purge_cell` or `purge_name`, a dry run unless `apply=True`. A delete (`block_days=0`) is undone by the next miss while the provider still has the name. A block (1..365 days) holds even when the cell is not cached, reads back as `Place("", "unknown", "purge")`, and no put replaces it, so messages show the coordinates until it expires | the purge's audit row, with its selector and count |
| The purge caller is not staff with `platform_settings`, or the selector is wrong (no or two selectors, a name under 3 characters) | `Forbidden`, or `Invalid(purge_invalid)`: the database's error, never `PlaceStoreUnavailable` | show the refusal | the error code |

## Have I Been Pwned (breached-password check)

| Failure | Adapter raises | Caller does | Operator sees |
|---|---|---|---|
| Outage, timeout, 5xx | `BreachCheckTemporary` | security chooses: staff password changes fail closed | the code; `api.pwnedpasswords.com` must stay in the egress allowlist |
| Empty or unreadable range body | `BreachCheckPermanent(bad_range_response)`, never "clean" | refuse the change | the code |
| Fake checker selected in production | `AdapterConfigError` at start-up | the process does not start | the start-up error |

Only the first five characters of the SHA-1 hash leave the process, and padding is requested, so the
response size says nothing about the password.

## Push

`none` validates every input exactly as a real gateway would and then drops the message, so a caller's bug is
caught today rather than when FCM arrives. It is always healthy.

## Photo store (disk, `DiskObjectStore` under `RADA_OBJECT_DIR`)

| Failure | Store raises | Caller does | Operator sees |
|---|---|---|---|
| A write, read, delete or listing fails (disk full, permission refused) or runs past `RADA_OBJECT_TIMEOUT_SECONDS` | `ObjectStoreUnavailable` (503, retryable); a write leaves no partial file | the upload answers `object_store_unavailable`; nothing was recorded, so the app may send it again | log event `objects.<call>_failed` with the error type |
| The folder is missing, is not a folder, is owned by root, or other users can open it | nothing at request time; the check creates nothing, since the runbook runs it as root | nothing | `radactl adapters check` fails on `objects-disk` and says which; `rada-api.service` creates the folder as the API user on start |

The API's readiness does not wait on the photo store: photos are one step of an install, and a broken folder
should not stop the rest of the API.

The nightly backup packs the folder into `rada-<stamp>.objects.tar` after the dump, encrypts and uploads it with
the dump (`docs/runbooks/restore.md`). A missing or unreadable folder logs `photo archive failed` and leaves the
manifest's `objects_file` empty; the database backup still completes, and the next restore drill reports "no
photo archive in this backup". The archive is a full copy every night: while it is written and encrypted the
backup folder briefly holds about twice the photos' size, and Spaces keeps `RADA_BACKUP_KEEP_DAYS` full copies.
When the photos pass a few GB, move to an incremental copy (only new keys each night).

## Database pool (all Postgres-backed adapters)

`rada.core.db.Db` waits at most 5 s for a pool connection and 10 s to open one, then raises `DbUnavailable`.
Both Postgres adapters also set a shorter deadline of their own with `asyncio.timeout` (meter 3 s, place
cache 2 s), so an exhausted pool turns into their port's unavailable error before the pool's bound is reached.

## Retry delays (every adapter)

An error's `retry_after` is `None` or a whole number of seconds from 1 to 86400. The value is rounded up and
clamped once, in `AdapterError`, so a provider that sends `Retry-After: 0`, `inf` or `1e400` cannot make the
outbox spin or have `alerts.notification_mark` refuse the value. A `Retry-After` the adapter cannot read (an
HTTP date, `nan`) becomes `None`, and the caller uses its own backoff.
