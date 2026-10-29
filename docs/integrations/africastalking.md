# Africa's Talking (SMS gateway adapter)

Adapter: `apps/api/rada/adapters/sms/africastalking.py`, selected with `RADA_SMS_GATEWAY=africastalking`.
Port: `apps/api/rada/adapters/sms/port.py` (`SmsGateway`). Contract tests:
`apps/api/tests/adapters/sms/contract.py`, run against this adapter in replay mode by
`test_africastalking.py` with cassettes under `tests/adapters/sms/cassettes/africastalking/`.

## Endpoints the adapter calls

| Purpose | Method and path | Host |
|---|---|---|
| Send one SMS | `POST /version1/messaging` (form encoded: `username`, `to`, `message`, optional `from`) | sandbox `api.sandbox.africastalking.com`, production `api.africastalking.com` |
| Health probe (balance) | `GET /version1/user?username=...` | same |

Authentication is the `apiKey` header; `Accept: application/json`. The host is chosen by
`RADA_AT_ENVIRONMENT=sandbox|production` from a fixed table; both hosts are the adapter's SSRF allowlist and
nothing else can be reached through its client. Timeouts: connect 2 s, read 10 s, no redirects, no proxy.

## Settings

| Setting | Required | Notes |
|---|---|---|
| `RADA_SMS_GATEWAY` | yes | `africastalking` or `fake` (default `fake`) |
| `RADA_AT_ENVIRONMENT` | no | `sandbox` (default) or `production` |
| `RADA_AT_USERNAME` | yes for this adapter | the sandbox username is literally `sandbox` |
| `RADA_AT_API_KEY` | yes for this adapter | generated in the dashboard; never in code, docs or fixtures |
| `RADA_SMS_SENDER_ID` | no | an approved alphanumeric sender id or short code; omitted means the shared default |
| `RADA_SMS_WEBHOOK_SECRET` | yes to accept delivery reports | random secret path segment; owned by the security track's settings block |
| `RADA_SMS_MAX_SEGMENTS` | no | default 3; longer bodies are rejected as `too_many_segments` |
| `RADA_SMS_UNIT_COST_CENTS` | no | default 80; only the budget meter's estimate before the provider answers |

`select()` refuses to start with the valid names listed when the gateway name is unknown, and with
`missing_setting` when the username or key is absent.

## Sandbox set-up (the user does this once)

1. Create an account at the Africa's Talking dashboard, open the sandbox app and generate an API key.
2. Put `RADA_AT_USERNAME=sandbox` and the key in `RADA_AT_API_KEY` in `/etc/rada/env` (or a local `.env`).
   Leave `RADA_AT_ENVIRONMENT=sandbox`.
3. Open the sandbox simulator (a virtual phone) and register the number you will send to; sandbox messages
   only reach simulator numbers.
4. In the sandbox app settings, set the SMS delivery report callback to
   `https://api.rada.priori.co.ke/webhooks/sms/africastalking/<RADA_SMS_WEBHOOK_SECRET>` once the API is up.
5. Record cassettes from the sandbox so the tests reflect a real response. Fill in the form
   `.local/sandbox.env` (git-ignored; one file for every provider), then from `apps/api` in PowerShell:

```
$env:RADA_RECORD_CASSETTES = "1"; ..\..\.venv\Scripts\pytest.exe tests/adapters -k record_sandbox -q -rs; Remove-Item Env:RADA_RECORD_CASSETTES
```

   This writes `sandbox_send_ok.json` and `sandbox_healthcheck_ok.json` beside the hand-written cassettes,
   never over them, with the username and `apiKey` reduced to their presence. A recording that still holds the
   API key is refused before it is written. From then on `test_sandbox_recordings_replay_through_the_adapter`
   replays each recording through the adapter. The failure cassettes stay hand-written because the sandbox
   cannot be made to fail on demand.

Production: an approved sender id (`RADA`) needs a registration with the provider and takes days; plan it
before the pilot. Switch `RADA_AT_ENVIRONMENT=production` and the production key together.

## Send response and status codes

Successful response (201) shape as documented by the provider:

```json
{"SMSMessageData": {"Message": "Sent to 1/1 Total Cost: KES 0.8000",
  "Recipients": [{"statusCode": 101, "number": "+2547XXXXXXXX", "status": "Success",
                  "cost": "KES 0.8000", "messageId": "ATXid_..."}]}}
```

Mapping into the port (`port.py` never sees these strings; they stop in the adapter):

| statusCode | Provider name | Port outcome |
|---|---|---|
| 100, 101, 102 | Processed, Sent, Queued | `SmsResult(accepted=True)` |
| 401 | RiskHold | `SmsTemporary(risk_hold)` |
| 405 | InsufficientBalance | `SmsTemporary(insufficient_balance, retry_after=3600)` |
| 407 | CouldNotRoute | `SmsTemporary(could_not_route)` |
| 500, 501 | InternalServerError, GatewayError | `SmsTemporary` |
| 402 | InvalidSenderId | `SmsPermanent(invalid_sender_id)` |
| 403 | InvalidPhoneNumber | `SmsPermanent(invalid_msisdn)` |
| 404 | UnsupportedNumberType | `SmsPermanent(unsupported_number_type)` |
| 406 | UserInBlacklist | `SmsPermanent(blacklisted)` |
| 409 | DoNotDisturbRejection | `SmsPermanent(do_not_disturb)` |
| 502 | RejectedByGateway | `SmsPermanent(rejected_by_gateway)` |
| anything else | | `SmsIndeterminate(unknown_provider_status)`: the message may have gone out |

HTTP-level failures follow `rada/adapters/http.py`: connect failures are temporary, a lost response after a
`POST` is indeterminate, 408/425/429/5xx are temporary with `Retry-After` honoured, other statuses permanent.
An empty `Recipients` list with a message containing "insufficient" is temporary; otherwise permanent
(`no_recipients`).

Cost: the provider returns `"KES 0.8000"` per recipient; the adapter parses it with `Decimal` into integer
cents (80). Sandbox cost is nominal; production cost depends on the network and the sender id type.

## Delivery reports (webhook)

The provider POSTs a form-encoded body to the callback URL once per message state change. Fields: `id`
(the `messageId`), `status`, `phoneNumber`, `networkCode`, `failureReason`, `retryCount`.

| Provider status | Port state |
|---|---|
| `Success` | `delivered` |
| `Failed`, `Rejected` | `failed` (with a `failure_reason` code, below) |
| `Sent`, `Submitted`, `Buffered` | `unknown` (in transit) |
| anything else | `unknown` (counted in `unknown_states`, never raised) |

The `id` must match the port's provider-id grammar, `[A-Za-z0-9_.:-]{1,100}` (`port.PROVIDER_ID`, the grammar
the database stores). An id outside it, or the provider's literal `None`, is `SmsPermanent(bad_delivery_report)`.
On a send, an accepted recipient whose `messageId` is outside the grammar is still `accepted`, with
`provider_id ""`: the message went, and no report can be matched to it.

`failure_reason` is a closed vocabulary (`port.FAILURE_REASONS`), never the provider's text. It is set only when
the state is `failed`; an empty `failureReason` gives `None`.

| `failureReason` | `failure_reason` |
|---|---|
| `UserInBlackList` | `blacklisted` |
| `InsufficientCredit` | `insufficient_credit` |
| `UserIsInactive` | `user_inactive` |
| `UserAccountSuspended` | `account_suspended` |
| `NotNetworkSubscriber` | `not_network_subscriber` |
| `UserNotSubscribedToProduct` | `not_subscribed_to_product` |
| `UserDoesNotExist` | `user_does_not_exist` |
| `DeliveryFailure` | `delivery_failure` |
| `InvalidLinkId` | `invalid_link_id` |
| anything else | `unknown_reason` (counted in `unknown_reasons`) |

Origin verification: the provider does not sign delivery reports and does not publish a stable source IP
range, so the only control is the secret path segment. `verify_origin(meta)` compares `meta.path_secret`
with `RADA_SMS_WEBHOOK_SECRET` in constant time and fails closed when either is missing. A forged report can
at most move a notification whose `provider_id` we issued, and only within the states the port allows.

The handler is `rada.alerts.delivery.DeliveryReports(db, gateway).receive(meta, form)`, run as `rada_api` behind
the guard: it checks the origin again, parses, and keeps the report with `alerts.delivery_report_record` under the
gateway's `name`, which the sender marked the notification with. Every receipt is answered with an empty 2xx; a
rejected origin raises `NotFound` (the uniform 404) and a database outage raises, so the provider retries. A report
never changes a notification. The route itself is deferred with the API (`docs/handoffs/requests-to-app.md`).

## Validation shared by every SMS adapter (in `port.py`)

- Destination: Kenyan mobile numbers only, normalised to `+2547XXXXXXXX` or `+2541XXXXXXXX`; accepts
  `07...`, `01...`, `2547...`, `+2547...` with spaces or dashes. Anything else is `invalid_msisdn`.
- Body: non-empty, no control or format characters except newline, GSM-7 aware segment count (160 single
  or 153 per concatenated part; UCS-2 70 or 67), at most `RADA_SMS_MAX_SEGMENTS` segments. Templates are
  plain text; nothing user-controlled is ever a format string.
- Idempotency key: 1 to 128 characters of `[A-Za-z0-9:_.-]`. The provider has no idempotency mechanism, so
  the outbox must call `send` once per key and treat `SmsIndeterminate` as "await the delivery report".

## Budget

`select(settings, meter=...)` wraps the gateway as `with_cost_reporting(with_retry(adapter))`. The meter
reserves `segments * RADA_SMS_UNIT_COST_CENTS` before the attempt, settles the provider's actual cost after
it, counts an indeterminate outcome as spent, and refuses with `BudgetExceeded` (a temporary error whose
`retry_after` reaches the next 03:00 Nairobi operating day) when the daily budget or message cap would be
exceeded. The refusal is outside the retry wrapper, so it is never retried inline.

Each gateway is composed for one purpose (`sms.select(settings, meter=..., purpose="otp" | "notice")`): the
API for login codes, the worker for notices. In production the meter is `PgCostMeter` over
`alerts.sms_budget_*`. Each class may use only its own share of the budget and of the message cap, measured on
its own use:

| Class | Share | Settable | Refusal | What it protects |
|---|---|---|---|---|
| notice | 70 % | 10 to 90 % | `notice_share` | logins keep working through an alert storm |
| OTP | 80 % | 50 to 90 % | `otp_share` | a login flood cannot silence every notice for the day |

The budget and the message cap are checked first, so a refusal names `budget` or `message_cap` when either
binds, and the class's share only after them. Spend settled with no reservation counts as notices, never against
OTP's share. Because both shares are under 100 %, one class alone never reaches the budget. The worker's role
holds only `alerts.sms_budget_reserve_notice`, so a worker can never spend as OTP.

The OTP ceiling was the user's decision of 2026-10-23 (80 %, BOARD Decisions). Its cost is that a real login can
be refused while money remains, so ops pages on OTP's share of the day (`otp_spent_cents` over `budget_cents` in
`sms_budget_status`) before the ceiling binds, and staff raise it with `alerts.sms_budget_set` during an
incident.

What the caller and the operator see for each failure: [failure-modes.md](failure-modes.md).

The other controls that protect the budget are upstream:
- numbers are Kenyan mobiles only (`validate_msisdn`);
- OTP sends are limited per phone (3 an hour) and per IP (20 an hour), and refused when the limiter's store is
  down (`rada/api/security/ratelimit.py`).

There is no global hourly OTP limit yet. That limit is the stronger fix for a spread-out flood, and it is
security's call.

## Limits and provenance

- Hand-written cassettes are `source: handwritten-from-docs` dated 2026-10-16; recordings are
  `sandbox_*.json` with `source: sandbox`. The tests assert the label is present on both.
- Replay proves the adapter handles what the provider said on `recorded_at`; provider drift is detected by
  the ops canary (`healthcheck()` plus a sandbox round trip), not by these tests.
- Rate limits on the provider side are not documented precisely; the budget meter and the outbox cadence
  are the effective limits.
