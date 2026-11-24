# Safaricom Daraja (M-Pesa C2B payment source adapter)

Adapter: `apps/api/rada/adapters/payments/daraja.py`, selected when `RADA_PAYMENT_SOURCES` includes `daraja`.
Port: `apps/api/rada/adapters/payments/port.py` (`PaymentSource`). Contract tests:
`apps/api/tests/adapters/payments/contract.py`, run against this adapter in replay mode by `test_daraja.py` with
cassettes under `tests/adapters/payments/cassettes/daraja/`. Property tests for the two money-critical parsers
(`TransTime` to UTC, amount to integer cents) are in `test_parsing_properties.py`.

## Endpoints the adapter calls

| Purpose | Method and path | Auth |
|---|---|---|
| Access token | `GET /oauth/v1/generate?grant_type=client_credentials` | HTTP Basic with consumer key and secret |
| Register C2B URLs | `POST /mpesa/c2b/v1/registerurl` | `Authorization: Bearer <token>` |
| Transaction status (reversal watch) | `POST /mpesa/transactionstatus/v1/query` | Bearer |
| Register a shortcode for Pull Transactions (once) | `POST /pulltransactions/v1/register` | Bearer |
| Pull Transactions (verifying billing money) | `POST /pulltransactions/v1/query` | Bearer |

Hosts are fixed per environment (`RADA_DARAJA_ENVIRONMENT`): sandbox `sandbox.safaricom.co.ke`, production
`api.safaricom.co.ke`. Both are the adapter's SSRF allowlist. The token is cached and refreshed sixty seconds
before `expires_in`; a `401` on a Bearer call clears the cache and raises a temporary error so the retry wrapper
fetches a fresh token once.

## Settings

| Setting | Required | Notes |
|---|---|---|
| `RADA_PAYMENT_SOURCES` | yes | comma list, for example `daraja,fake`; default `fake`. `none` switches payments off and stands alone: no caller passes the origin check, the statement is empty, and registration and status are refused. Production refuses `fake` at start-up (`fake_payment_source_in_production`), since it trusts any caller on the host |
| `RADA_DARAJA_ENVIRONMENT` | no | `sandbox` (default) or `production` |
| `RADA_DARAJA_CONSUMER_KEY`, `RADA_DARAJA_CONSUMER_SECRET` | yes for this adapter | from the Daraja app; never in code, docs or fixtures |
| `RADA_DARAJA_IP_ALLOWLIST` | no | comma list of IPs or CIDRs that may post callbacks; overrides the built-in Safaricom list. Public networks only, at most /24 (IPv4) or /48 (IPv6): anything else stops the source and env-check with `invalid_allowlist` |
| `RADA_DARAJA_INITIATOR_NAME`, `RADA_DARAJA_SECURITY_CREDENTIAL` | for `status()` only | the B2C/API initiator and its pre-encrypted credential (see below) |
| `RADA_DARAJA_CALLBACK_BASE_URL` | for `status()` and `radactl adapters daraja-urls` | where Safaricom reaches the API, e.g. `https://api.<host>`: https, no query or fragment, none of the refused words. With `RADA_DARAJA_WEBHOOK_KEY` it builds every callback URL; a bad one stops start-up (`bad_callback_base_url`) |
| `RADA_PAYMENTS_MAX_AMOUNT_CENTS` | no | default 50 000 000 (KES 500 000); larger amounts are rejected as `amount_out_of_range` |

## Callback URL rule the provider enforces

Safaricom rejects C2B and status callback URLs that contain the words `mpesa`, `m-pesa`, `safaricom`, `exe`,
`cmd`, `sql` or `query`, and requires https on a public hostname. The adapter checks this before any network
call and raises `invalid_callback_url` with the offending words. The platform plan's path
`/mpesa/c2b/{shortcode}/{secret}` therefore cannot be registered. The paths, served by
`rada/api/routers/payment_webhooks.py` only when `RADA_PAYMENT_SOURCES` names `daraja`, are:

| Purpose | Path | Secret |
|---|---|---|
| Confirmation | `POST /payments/c2b/{shortcode}/{secret}` | `c2b_path_secret(key, shortcode)` |
| Validation | `POST /payments/c2b/{shortcode}/{secret}/validate` | the same |
| Billing confirmation (Rada's own paybill) | `POST /payments/billing/{shortcode}/{secret}` | `billing_path_secret(key, shortcode)` |
| Billing validation | `POST /payments/billing/{shortcode}/{secret}/validate` | the same |
| Status result | `POST /payments/status/result/{secret}` | `status_path_secret(key, "result")` |
| Status timeout | `POST /payments/status/timeout/{secret}` | `status_path_secret(key, "timeout")` |
| Pull callback | `POST /payments/pull/{secret}` | `pull_path_secret(key)` |

`key` is `RADA_DARAJA_WEBHOOK_KEY`; each secret is 64 hex characters, an HMAC-SHA256 of the door's purpose, so a
new till needs no env edit and one door's secret never opens another. An unset key closes every door (404),
and a wrong secret or origin gets the same 404. A confirmation is stored before it is judged, with the door's
shortcode (`payments.inbox.door_shortcode`); a body paid to another shortcode is kept as `mismatch` /
`shortcode_mismatch`, never credited. `payments.inbox_mark_parsed` checks it, so it holds whoever judges the row, the
webhook or the sweeper. The paths come
from one table, `CALLBACK_PATHS` in `rada/adapters/payments/daraja.py`, which both the routes and the URL builder
read. `radactl adapters daraja-urls [--c2b <shortcode>]... [--billing <shortcode>]...` prints every URL with its
secret, to stdout only: run it on the host that registers them, never into a log or a note. Status queries build
their own two URLs, so no setting holds a secret in plain text.

## Sandbox set-up (the user does this once)

1. Create a developer account at the Daraja portal and an app with the "Lipa na M-Pesa Sandbox" product; copy the
   consumer key and secret into `RADA_DARAJA_CONSUMER_KEY` and `RADA_DARAJA_CONSUMER_SECRET`.
2. The sandbox shortcode (`600000` to `600999` range, shown in the portal under test credentials) stands in for a
   paybill. Put it in the canary tenant's payment target.
3. Register the URLs once the API is reachable over https: `await source.register(shortcode, confirmation_url,
   validation_url)` through `radactl` (app session) or a one-off script; in production a shortcode can be registered
   only once, so a wrong URL means a support ticket with Safaricom.
4. Use the portal's C2B simulator to post a confirmation to the registered URL. The simulator's source IP may not
   be in the published list; during sandbox testing set `RADA_DARAJA_IP_ALLOWLIST` to include it, and remove the
   override for production.
5. Status queries need an initiator: in the portal, note the test initiator name and generate the security
   credential (the initiator password encrypted with Safaricom's public certificate; the portal has a tool for
   this). Put the result in `RADA_DARAJA_SECURITY_CREDENTIAL`. We deliberately do not encrypt in code, so no
   certificate distribution and no cryptography dependency in this adapter.
6. Record cassettes: fill in the form `.local/sandbox.env` (git-ignored) and run the recorder as in
   [africastalking.md](africastalking.md) step 5; one command records both providers. It fetches a token,
   registers the URLs for your sandbox shortcode, and, when the initiator fields are filled, sends one status
   query. The shortcode, URLs, initiator and security credential are kept only as present, the access token is
   scrubbed from the response, and a recording that still holds any credential is refused before it is written.

7. Pull Transactions, for Rada's billing paybill: add `RADA_DARAJA_PULL_NOMINATED_NUMBER` to the form (a
   Safaricom number to nominate) and run the same recorder. It registers the sandbox shortcode for pulls
   and pulls the last 47 hours. That writes `sandbox_pull_register_ok.json` and `sandbox_pull_query_ok.json`. The
   dates, the number and the callback URL are kept only as present, and each payer number in the answer is
   scrubbed. This is the check of the open points under "Pull Transactions".

## Production go-live (checked 2026-11-02; nothing here switches payments on)

Payments stay off until the user says so in the session doing the switch. `/etc/rada/env` keeps
`RADA_PAYMENT_SOURCES=none` until then; production refuses `fake` at start-up.

**Blockers for the sessions, before any user step that touches Safaricom:**
- **Public webhook routes: BUILT 2026-11-02 night and APPROVED by ops-and-security-4's code read, with every
  finding closed; uncommitted.**
  `rada/api/routers/payment_webhooks.py` serves every path in the table above, mounted only when
  `RADA_PAYMENT_SOURCES` names `daraja`. Green on PG: the routes and the intake, tests/api, tests/security and
  tests/adapters/payments; after the door-shortcode column (0052), the routes with tests/payments, and the billing
  races with the worker's inbox. Before any registration, the user sets `RADA_DARAJA_WEBHOOK_KEY` (32 to 256 of
  `A-Z a-z 0-9 + / = _ . ~ -`; any other shape stops start-up) in `/etc/rada/env`, and
  `RADA_DARAJA_CALLBACK_BASE_URL` for status queries and `radactl adapters daraja-urls`.
  The status doors' secrets are derived from the key too (2026-11-02 night, ops-and-security-3's decision).
- **The Pull sandbox recordings (set-up step 7) come first.** They settle the open points under "Pull
  Transactions" before billing money depends on them. Step 6's (token, registration, status) were recorded on
  2026-10-23.
- **Tenants' tills and paybills:** the reversal watch needs an initiator per owning organisation, which is not built
  (see "Whose transactions the initiator can query"). Rada's own billing paybill needs only one initiator.

**The user's steps, in order.** Secrets go only into `/etc/rada/env`, typed by the user, and never into chat, email,
a doc or a session.
1. **Shortcode.** Have Rada's billing paybill and admin access to its M-Pesa Organisation Portal.
2. **API operator (the initiator).** In that portal, go to Operators, pick the shortcode, and add an operator with
   access channel API.
3. **Production app.** On the Daraja portal, run Go Live for the shortcode with that operator's username, with C2B
   (register URL) and Transaction Status. Apply for Pull Transactions on the billing paybill; Safaricom must approve
   it.
4. **Security credential.** Encrypt the operator's password with the portal's tool and Safaricom's production
   certificate.
5. **Fill `/etc/rada/env`.**
   - The user types `RADA_DARAJA_CONSUMER_KEY`, `RADA_DARAJA_CONSUMER_SECRET`, `RADA_DARAJA_INITIATOR_NAME`,
     `RADA_DARAJA_SECURITY_CREDENTIAL` and `RADA_DARAJA_WEBHOOK_KEY`.
   - A session may set `RADA_DARAJA_CALLBACK_BASE_URL` (no secret in it).
   - A session may set `RADA_DARAJA_ENVIRONMENT=production`.
   - Leave `RADA_DARAJA_IP_ALLOWLIST` empty, so the built-in list applies, with no sandbox override.
   - `radactl ops env-check` must pass.
6. **Nominated number for Pull.** Choose the organisation's Safaricom number as it is registered in the portal.
7. **Register each shortcode once.** In production a shortcode registers only once, and a wrong URL means a support
   ticket with Safaricom.
   - A session prepares the exact URLs: host `api.radatrack.veripay.ke` and the paths in the table. The adapter refuses
     the words in the rule above before any call.
   - The user approves in that session.
   - Then run `register` for C2B and `pull_register` for Pull (registration step under "Pull Transactions").
8. **First live payment, then the switch.** The switch is `RADA_PAYMENT_SOURCES=daraja` and a restart. Pay one small
   real amount into the paybill and check four things:
   - the confirmation arrives and the origin check accepts it (nginx sets `X-Real-IP`, `deploy/nginx/rada-api.conf`);
   - a pulled line verifies it within one `billing.verify_pull` run (about 5 minutes);
   - a `status()` query answers `completed`;
   - the points above that are marked "record it from the first production query" get recorded.

Until Pull is approved and registered, no real tenant money is taken.

## Confirmation and validation payloads

Both arrive as JSON with the same shape:

```json
{"TransactionType": "Pay Bill", "TransID": "RKJ3HD7Q0P", "TransTime": "20261016140509", "TransAmount": "1500.00",
 "BusinessShortCode": "600986", "BillRefNumber": "KDA 123X", "InvoiceNumber": "", "OrgAccountBalance": "49197.00",
 "ThirdPartyTransID": "", "MSISDN": "254711000000", "FirstName": "JOHN", "MiddleName": "", "LastName": "DOE"}
```

`parse(raw)` returns `PaymentMessage(trans_id, amount_cents, trans_time_utc, shortcode, account_ref, msisdn_masked,
payer_name, raw, kind)`:

- `trans_id`: upper-cased, 6 to 32 letters or digits; the idempotency key for the payment inbox.
- `amount_cents`: strict grammar `^\d{1,12}(\.\d{1,2})?$` on the string form; `Decimal` and `int` accepted; a
  `float` is converted through `repr`, exact below a billion shillings. `1e2`, `100,00`, `-100`, `0`, `100.001`
  are all `invalid_amount`. Decode the HTTP body with `rada.adapters.payments.decode_json` (parses numbers as
  `Decimal`) so floats never enter.
- `trans_time_utc`: `TransTime` is `YYYYMMDDHHMMSS` in Africa/Nairobi; converted to an aware UTC datetime;
  the round trip is property-tested over fifteen years.
- `shortcode`: 5 to 7 digits; the app compares it with the shortcode in the URL path.
- `account_ref`: `BillRefNumber` trimmed, single-spaced, upper-cased (plate matching happens in the app).
- `msisdn_masked`: `254711***000` for a real number; Safaricom now hashes `MSISDN` for most callbacks, in which
  case the first eight characters of the hash plus `...` are kept. The full value stays only in `raw`.
- `payer_name`: first, middle and last names joined and single-spaced.
- `kind`: `paybill` for `Pay Bill`, `till` for `Buy Goods`, otherwise `unknown`.
- `raw`: the payload exactly as received, for the inbox row and the nightly invariant job.

**The billing door** is the same confirmation, sent by Safaricom for Rada's own paybill to the confirmation URL
registered for it: another path, with its own path secret. Its body is the same shape, so the same `parse` reads
it. The route appends it to the inbox as source `daraja_billing`, not `daraja_c2b`. The worker's inbox sweeper maps
inbox sources to adapters (`INBOX_SOURCES` in `rada/worker/compose.py`), and already maps `daraja_billing` to this
adapter, so a billing row is judged as soon as the route appends it.

Responses the app must return, built by `ack_payload`:

| Call | Payload |
|---|---|
| `ack_payload("confirmation")` | `{"ResultCode": 0, "ResultDesc": "Success"}` |
| `ack_payload("validation")` | `{"ResultCode": "0", "ResultDesc": "Accepted"}` |
| `ack_payload("validation", False, reason)` | `{"ResultCode": "C2B000NN", "ResultDesc": "Rejected"}` with `invalid_msisdn` 11, `invalid_account` 12, `invalid_amount` 13, `invalid_kyc` 14, `invalid_shortcode` 15, anything else 16 |

## Origin verification

`verify_origin(meta)` accepts only when `meta.client_ip` (the address nginx sets in `X-Real-IP`, resolved by the
security track's `webhook_guard`) is inside the allowlist. The built-in list is the set of Safaricom callback
addresses published in the Daraja documentation and developer forum as of 2026-10-16:

```
196.201.214.200  196.201.214.206  196.201.213.114  196.201.214.207  196.201.214.208  196.201.213.44
196.201.212.127  196.201.212.138  196.201.212.129  196.201.212.136  196.201.212.74   196.201.212.69
```

This list is community-grade evidence and changes without notice (ADR-0015, evidence audit). Rejections are
counted in `origin_rejected` and must be logged with the IP by the app so a list change is visible within an
hour through the payment feed lag gauge. Review the list quarterly and after any Safaricom platform notice;
`RADA_DARAJA_IP_ALLOWLIST` lets ops hot-patch it without a release.

## Transaction status (asynchronous)

`status(trans_id, shortcode)` submits a `TransactionStatusQuery` and returns `PaymentStatus(state="pending",
query_ref=ConversationID)`. The answer arrives later on the status result URL (or the timeout URL) as

```json
{"Result": {"ResultType": 0, "ResultCode": 0, "ResultDesc": "...", "OriginatorConversationID": "...",
 "ConversationID": "AG_...", "TransactionID": "RKJ3HD7Q0P",
 "ResultParameters": {"ResultParameter": [{"Key": "TransactionStatus", "Value": "Completed"},
                                           {"Key": "Amount", "Value": 1500}, {"Key": "ReceiptNo", "Value": "RKJ3HD7Q0P"}]}}}
```

`parse_status_result(raw)` maps `TransactionStatus` to `completed | reversed | pending | failed | unknown`; a
non-zero `ResultCode` (query failed, initiator wrong, timeout) gives `unknown` and increments `unknown_states`
so a provider vocabulary change never becomes an outage. The result handler persists and emits; the worker
decides (`reversed` re-flags the trip exactly once).

### Whose transactions the initiator can query (checked 2026-10-26)

An initiator is an API operator that the shortcode's owner creates in the M-Pesa Organization Portal under one
shortcode ("Go to Operators, and select the corresponding Short Code to add an operator", access channel API), and
Daraja's Go Live step ties an app to a shortcode by that operator's username. The adapter holds one initiator for
every `status()` call, so it can query only the organisation that initiator was created under; a query on any
other shortcode is refused by Safaricom and comes back as a non-zero `ResultCode`, that is `unknown`, never a
false `completed`. Evidence is community-grade (an integrator's knowledge base and the go-live guides; Safaricom
does not publish the rule), so confirm it on the production app before go-live.

What follows from it:

- Rada's own billing paybill: one initiator created on that paybill is enough.
- Tenants' tills and paybills: a reversal watch needs an initiator per owning organisation, created by the owner
  and handed to Rada encrypted, plus a per-shortcode lookup in place of the single setting. Not built; nothing
  calls `status()` yet (2026-10-26), so no tenant's watch is silently failing today.
- `IdentifierType` is sent as `4` (organisation shortcode). The documented codes are `1` MSISDN, `2` till and
  `4` shortcode; which one a Buy Goods till's query takes is unverified, so record it from the first production
  query.

## Pull Transactions (verifying billing money)

Money paid into Rada's own paybill settles a tenant's invoice only once Rada's own authenticated call to Safaricom
shows the same transaction (`specs/billing.md` 5.2, path P; the user chose Pull on 2026-10-26). The C2B
confirmation alone is believed only as far as the origin check, and a forger who passes that knows the TransID
they invented.

The port is `StatementSource.pull(shortcode, start, end, offset=0) -> StatementPage`, separate from
`PaymentSource` because only Daraja keeps a statement. `select_statement_source(settings)` gives Daraja when
`RADA_PAYMENT_SOURCES` names it, otherwise the fake, otherwise `none` (an empty statement), and refuses at start-up
when none of them is named. It is wrapped in
`RetryingStatementSource`: a pull changes nothing, so a lost answer is temporary and asked again
(`READ_ERRORS`), unlike a lost answer to a registration.

What goes out and what comes back:

- **Request.** `{"ShortCode", "StartDate", "EndDate", "OffSetValue"}`. The times are Nairobi wall-clock time,
  `YYYY-MM-DD HH:MM:SS`, and the offset is a string from `"0"`.
- **The window is checked before any call.** Both instants must be aware, the start before the end, at most 48
  hours apart (`PULL_SPAN`, the provider's limit), and the offset 0 to 10,000,000. Otherwise the pull raises
  `pull_window_invalid` or `pull_offset_invalid`. How far back the window may start is the database's
  `billing.pull_window`.
- **`ResponseCode` `1000`** lists the rows under `Response`, documented as a list holding one list. A flat list is
  read the same way.
- **`1001`** is "no records", an empty page with `next_offset` None. Any other code is
  `PaymentPermanent(pull_rejected)`, never an empty statement. A `1000` with no list is `bad_pull_response`.
- **Paging.** `next_offset` is the offset plus the rows returned. The caller pulls again until a page comes back
  empty. The page size is not documented, so the empty page is the only end signal, at the cost of one call.
- **No order.** The order of rows across or within pages is not documented, so nothing may infer from a page how
  much of the range it covers. Only a range whose every page was stored counts as pulled: the worker then calls
  `billing.statement_pulled` with the range's end, and the next range starts from that mark.
- **Each row becomes a `StatementLine`:**
  - `trans_id` is `transactionId`, uppercased;
  - `amount_cents` is `amount`, by the same strict grammar as C2B but with no ceiling, because the statement is
    evidence;
  - `trx_at` is `trxDate` in UTC;
  - `bill_ref` is `billreference`, normalised as C2B's `BillRefNumber`, at most 40 characters;
  - `kind` is `transactiontype`, lowercased, or `unknown`.
  - `msisdn`, `sender` and `organizationname` are never kept.
  - A row with no readable id, amount or time is dropped and counted in `refused`, and in `pull_refused` on the
    adapter. Report it, because a row that cannot be read cannot verify anything.
  - So is a row whose time lies more than a day (`PULL_LINE_SLACK`) outside the range asked for. It is not a line
    of that range. `billing.statement_record` refuses a whole page holding a time more than 7 days from now, so one
    bad date would otherwise fail its range on every run.

Matching is the caller's: a statement line with the same TransID, shortcode and amount verifies a receipt
(`billing.statement_record`, then `billing.job_verify_receipts`, which the worker job `billing.verify_pull` runs
every 5 minutes after its pulls). The time is not part of the match.

**Registration, once per shortcode (the user, at go-live).**
1. Apply to Safaricom for Pull Transactions on Rada's billing paybill. Production needs their approval.
2. Choose the nominated number: the organisation's Safaricom number, as registered in the M-Pesa portal.
3. With the production credentials, run once:
   `await source.pull_register(shortcode, nominated_number, callback_url)`.
   - The number is accepted as `07...`, `01...` or `254...` and sent in the `254` form.
   - The callback URL passes the same rule as the C2B URLs. Use `https://api.radatrack.veripay.ke/payments/pull/<secret>`
     (no route serves it yet).
   - `PullRegistration.already` is true when Safaricom answers that the shortcode was registered before, which is
     as good as new.
   - Never log the nominated number.

**Open points, unverified until the first sandbox recording (step 7 of the set-up):**
- **The method.** The documentation mirror says the query is a `GET` with a JSON body, while two SDKs send a
  `POST`; the adapter sends `POST`. A `405` or `404` on the first recording means it should be `GET`.
- **The zone of `trxDate`.** The documented sample is `2020-08-05T10:13:00Z`. If Safaricom really sends Nairobi
  time marked `Z`, every `trx_at` is 3 hours late. Compare one pulled line with the same payment's C2B
  `TransTime`. Only the reconciliation day depends on it, not the match.
- **`billreference` against `BillRefNumber`.** The verify job needs a line's account text to equal its
  confirmation's, compared trimmed and in any case, because that text chose the tenant. Both are normalised the same
  way here. If Safaricom gives the payer's text differently in the two APIs, every receipt is held with why
  `reference`, so compare one pulled line with the same payment's confirmation.
- **The transaction types.** Only `c2b-pay-bill-debit`, the documented sample, counts as a payment
  (`billing.statement_pays`). Note every `transactiontype` the recording shows.
- **Order and listing lag.** Note the order the rows come in, and how long after its `trxDate` a payment first
  appears in a pull. Each range overlaps the last by 10 minutes (`billing.pull_window`), which assumes it appears
  within 10 minutes; a longer lag needs a longer overlap.
- **The callback URL.** What Safaricom sends to it, if anything, is not documented.
- **Reversals.** Whether a reversal shows as its own row (another `transactiontype`, or a negative amount, which
  the parser refuses and counts) is not documented. Pull has no status field, so the reversal watch stays with
  Transaction Status.

Evidence: a community mirror of the Daraja documentation (register and query shapes, codes `1000` and `1001`, the
48-hour limit), and an SDK's sandbox captures (`Response Status` with a space on a repeat registration, and
`RequestID` in place of `ResponseRefID` on an empty query). Both spellings are read.

## Error mapping

| Situation | Port outcome |
|---|---|
| Connect failure, 5xx, 429, lost response on the token `GET` | `PaymentTemporary` |
| Lost response on a `POST` (register, status) | `PaymentIndeterminate`: registration may have happened; check the portal before retrying |
| 400 or 401 on the token call | `PaymentPermanent(bad_credentials)` |
| 401 on a Bearer call | `PaymentTemporary(token_rejected)`, cache cleared |
| other 4xx with `{"requestId", "errorCode", "errorMessage"}` | `PaymentPermanent(provider_rejected)` with `errorCode` in `detail`, never in the message |
| `ResponseCode` not all zeros (`"0"` in the docs; a sandbox URL registration on 2026-10-23 answered `"00000000"` with `ResponseDescription` `"Success"`, recorded in `sandbox_register_ok.json`) | `PaymentPermanent(register_rejected | status_rejected)` |
| Pull: lost answer, 500, 502, 504 or deadline on the query | `PaymentTemporary`: the query changes nothing, so it is asked again |
| Pull: a window or offset outside the rules, a bad shortcode, number or callback URL | `PaymentPermanent(pull_window_invalid | pull_offset_invalid | invalid_shortcode | invalid_nominated_number | invalid_callback_url)`, before any call |
| Pull: `ResponseCode` other than `1000` or `1001`; `1000` with no list; a registration status other than `1000` or `1001` | `PaymentPermanent(pull_rejected | bad_pull_response | pull_register_rejected)`, the code in `detail` |

What the caller and the operator see for each failure: [failure-modes.md](failure-modes.md).

## Limits and provenance

- Hand-written cassettes are `source: handwritten-from-docs` dated 2026-10-16; shapes follow the Daraja
  documentation, including Safaricom's `OriginatorCoversationID` spelling (both spellings are accepted).
  Recordings from the sandbox sit beside them as `sandbox_healthcheck_ok.json`, `sandbox_register_ok.json` and
  `sandbox_status_ok.json` (see Sandbox set-up, step 6).
- The Pull cassettes, `pull_two_pages.json` and `pull_register_ok.json`, are hand-written on 2026-10-26 from the
  sources under "Pull Transactions". No Pull recording exists yet (set-up, step 7).
- Replay proves the adapter handles what the provider documented; drift is the canary's job (ops track).
- The sandbox cannot be made to fail on demand, so the failure cassettes stay hand-written.
- Daraja rate limits are not published; the register call is rare and the status query runs nightly per payment,
  so the retry policy (three attempts, jittered) is the only pacing.
