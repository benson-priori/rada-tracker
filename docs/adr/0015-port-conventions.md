# ADR-0015: Port and adapter conventions

## Status
Accepted (2026-10-16, track A)

## Context

Plan ADR-014 says every external dependency (SMS gateway, geocoder, payment source, clock, TOTP,
breached-password check, push) sits behind a small `typing.Protocol` with typed results and a typed
error family, that adapters are packages selected by one setting, and that a `fake` adapter exists
for every port from day one. The hand-off for track A lists the conventions to follow. This ADR
writes them down as the rule every port under `rada/adapters/` obeys, records what the-fool review
changed, and names the places where the conventions deliberately deviate from the hand-off text.

Forces: one developer and six weeks; attackers include agentic swarms, so every outbound URL is
fixed configuration and every inbound webhook is verified; money must never be lost or double
counted; a provider swap must never need a database migration (plan pre-mortem 10); tests must run
in a few seconds with no network.

## Decision

### Layout

One package per port under `rada/adapters/<port>/`:

| File | Holds |
|---|---|
| `port.py` | the `Protocol`, frozen result dataclasses, the error family, pure validation helpers shared by every adapter |
| `fake.py` | the fake adapter used by tests and the canary |
| `<provider>.py` | one module per provider |
| `decorators.py` | provider-agnostic wrappers for this port (`with_retry`, `with_cost_reporting`, `with_cache`, `with_rate_limit`) |
| `__init__.py` | `registry` (names to factories) and `select(settings) -> Port` |

Shared infrastructure lives beside them: `rada/adapters/errors.py` (base error classes and
`HealthResult`), `rada/adapters/http.py` (the only way to build an outbound HTTP client),
`rada/adapters/registry.py`, `rada/adapters/retry.py`, `rada/adapters/ratelimit.py`,
`rada/adapters/cache.py`, `rada/adapters/startup.py` (health gate for process start and the canary).
`rada/adapters/clock/` is a port like the others and is the time source for retry, rate limit and
cache, so tests control time instead of sleeping.

### Errors

`AdapterError` is the base. Three outcome classes, not two:

| Class | Meaning | Caller action |
|---|---|---|
| `Temporary` | the request did not take effect and may succeed later (connect error, 503, 429, 408, 425, any 5xx to a safe `GET`, provider says retry) | retry with backoff, then dead-letter |
| `Permanent` | the request will never succeed as given (bad number, bad amount, auth failure, provider says rejected) | dead-letter and alert |
| `Indeterminate` | the request may have taken effect (read timeout after the body was sent, connection dropped mid-response, the attempt deadline, a 500, 502 or 504 to a `POST`, since a gateway can time out upstream after the provider acted; amended 2026-10-23 on review F1) | do not retry blindly; record `unknown` and reconcile from a delivery report or a status query |

Each port subclasses them into its own family (`SmsError`, `SmsTemporary`, `SmsPermanent`,
`SmsIndeterminate`) so a caller can catch the port family or the outcome class. Every error carries a
stable `code` (snake_case, documented in the port module) and never a raw provider payload in its
message. Adapters translate every `httpx` exception and every provider status into one of these;
no `httpx` exception escapes an adapter. `with_retry` retries `Temporary` only. An error's `retry_after` is
`None` or whole seconds from 1 to 86400, rounded up and clamped once in `AdapterError` (added 2026-10-23), so
a hostile or careless provider `Retry-After` can never reach the outbox as a value it refuses.

`AdapterConfigError` (a `Permanent`) is raised at construction when a required setting is missing,
a selection name is unknown (the message lists the valid names) or a base URL fails the SSRF guard.

### Results

Plain frozen dataclasses with normalised fields only. Provider identifiers are opaque strings
named `provider_id` or `provider_ref`. State fields are small closed vocabularies (for example
`delivered | failed | unknown`); an unrecognised provider state maps to `unknown` and increments a
counter, it never raises. The only port that keeps a raw provider payload is `PaymentSource`
(`PaymentMessage.raw`), because the nightly reconciliation and the invariant job need the exact
confirmation as received. Nothing else stores provider shapes.

### Health

Every adapter implements `async def healthcheck(self) -> HealthResult(ok, adapter, detail,
latency_ms)`. Health checks are read-only and cheap (balance query, status endpoint, token fetch)
and never echo a credential. `rada/adapters/startup.py` runs them; the worker refuses to start when
a required adapter is unhealthy and the ops canary calls the same function.

### Idempotency

Every send-like call takes `idempotency_key`. The fake adapters store the key with the payload: the
same key with the same payload returns the first result and sends nothing; the same key with a
different payload raises `Permanent(code="idempotency_key_reused")`. Where the provider has no
idempotency mechanism (Africa's Talking SMS has none) the contract test documents that the guarantee
is the caller's: the notifications outbox must not call `send` twice for one key, and an
`Indeterminate` outcome is reconciled by the delivery report, never by a resend.

### Decorators

Provider-agnostic wrappers per port, each a small class implementing the same Protocol. Composition
order matters and is fixed in `select()`:

- SMS: `with_cost_reporting(with_retry(adapter))`. The meter is outermost so a budget refusal is not
  retried by the inner policy; the outbox retries it on its own schedule. The meter reserves the
  estimated cost before the attempt and settles after it; an `Indeterminate` outcome settles as
  spent (conservative), so a slow provider cannot run the budget past its limit.
- Geocoder: `with_cache(with_rate_limit(with_retry(adapter)))`. Cache hits never consume rate
  tokens; the limiter waits up to a bound then raises `Temporary(code="rate_limited")`.
- Payment source: `with_retry` around `register` and `status` only; `parse` and `verify_origin`
  are pure and never retried.

### Outbound HTTP (SSRF guard)

`rada/adapters/http.py:client(base_url, allow, ...)` is the only constructor of
`httpx.AsyncClient` in the code base. It enforces at construction: scheme `https`, or `http` only
for loopback hosts (the self-hosted Nominatim container); host present in the adapter's fixed
`allow` set; no IP literals except loopback; no userinfo in the URL. It sets connect 2 s, read 10 s,
write 10 s, pool 2 s, `follow_redirects=False`, `trust_env=False` (no proxy from the environment),
and installs a request hook that rejects any request whose host is outside `allow`, so an adapter
bug that builds an absolute URL from data is stopped at runtime, not only at construction. Provider
hosts are chosen by an environment setting (`sandbox | production`) from a table inside the adapter,
never from a free-form URL setting; the one free-form URL (`RADA_NOMINATIM_URL`) must pass the same
guard. A test asserts no adapter module reads a URL from a method argument.

### Contract tests and replay

`tests/adapters/<port>/contract.py` holds one test class per port written against a scenario
harness (`ok`, `temporary`, `permanent`, `indeterminate`, `invalid_input`, `healthy`,
`unhealthy`, plus port-specific ones). Every adapter gets a test module that subclasses it and
supplies the harness: the fake flips flags, a real adapter loads a cassette. A real adapter is done
when the contract passes unchanged.

Cassettes under `tests/adapters/<port>/cassettes/<provider>/*.json` are ordered request and
response pairs played through `httpx.MockTransport`; an unexpected request, a wrong method, path
or form field, or an unconsumed interaction fails the test. Each cassette carries `recorded_at` and
`source`. Honesty rule: replay proves the adapter handles what the provider said on `recorded_at`;
it cannot prove the provider still says that. Drift is caught by the canary (track B) which calls
`healthcheck()` and a sandbox round trip on a schedule, and by the `unknown` mapping that keeps an
unrecognised state from becoming an outage. Until the user creates sandbox accounts, cassettes are
`source: handwritten-from-docs` and say so; `RADA_RECORD_CASSETTES=1` with sandbox credentials
re-records them with secrets scrubbed.

### Selection

`RADA_SMS_GATEWAY=africastalking|fake`, `RADA_GEOCODER=nominatim|google|fake`,
`RADA_PAYMENT_SOURCES=daraja,fake` (comma list; `none` alone switches payments off), `RADA_PUSH_GATEWAY=none|fake` (`fcm` after MVP),
`RADA_TOTP_VERIFIER=rfc6238|fake`, `RADA_BREACHED_PASSWORD_CHECKER=hibp|fake`. Defaults are the
fakes so a half-configured process can never talk to a real provider by accident; production sets
every name explicitly in `/etc/rada/env`, and refuses a fake where it would hide a missing control
(the breach checker, the geocoder, the payment source). Unknown names fail at start-up with the valid list.
Per-tenant parameters (sender id, shortcode, callback secret) are arguments to port methods, never
adapter configuration, so one adapter instance serves every tenant.

## The Fool review (all five modes, run before building)

### Expose my assumptions

| # | Assumption | Verdict |
|---|---|---|
| 1 | Two error classes (retry or dead-letter) cover every provider failure | False. A timeout after the body is sent is neither. Added `Indeterminate`; `with_retry` does not retry it; the cost meter counts it as spent. |
| 2 | Replay tests are honest tests of the real adapter | Only for adapter logic. They are blind to provider drift. Cassettes carry `recorded_at` and `source`, hand-written ones are labelled, drift detection is the canary. |
| 3 | A fake from day one keeps the seam real | Only if validation lives in `port.py` and both adapters use it; otherwise the fake accepts input the provider rejects. Validation (E.164, GSM-7 segments, control characters, amount grammar) is shared. |
| 4 | One setting per port is enough | True for selection; false for per-tenant data. Sender id, shortcode and secrets are method arguments. |
| 5 | "Idempotency key unique per logical message" is well defined | Defined now: same key plus same payload is a retry; same key plus different payload is a bug and raises; different keys with identical payload are allowed (the budget breaker, not the adapter, stops storms). |

### Argue the other side

Antithesis: ports for everything is ceremony for a solo developer with six weeks; call Africa's
Talking directly and extract a seam when a second provider is real. Strongest points: abstractions
built before the second implementation are usually wrong; a decorator zoo and contract suites are
maintenance; the fake can drift from the provider and give false confidence.

Synthesis (risk mitigation pattern, confidence HIGH): the fake is not speculative, it is required
today by the test suite and the canary (plan ADR-010), so the seam is exercised from the first
commit. The concession to the antithesis: ports stay at three to five methods, the registry is a
dict, decorators are plain classes with an explicit composition order, there is no plugin discovery
and no generic proxy, and a decorator is built only where a consumer exists now.

### Find the failure modes (pre-mortem, April 2027)

| # | Failure | Mitigation built in |
|---|---|---|
| 1 | Double sends: a provider slowdown made every send time out after delivery, the retry policy resent, 1,800 duplicate SMS, and the budget breaker never tripped because it counted only successes | `Indeterminate` class, meter reserves before the attempt, retry never touches `Indeterminate` |
| 2 | Cassette rot: tests green for months while the provider changed a field | labelled cassettes, `unknown` state mapping, lenient parsing of non-essential fields (cost, state), strict parsing of essential ones (amount, id, time), canary |
| 3 | Safaricom IP ranges changed and every callback was rejected silently over a weekend | allowlist is a default list overridable by `RADA_DARAJA_IP_ALLOWLIST`, rejections are logged with the IP and counted, the raw body is persisted by the app before `parse` so nothing is lost |
| 4 | Operator typed a wrong base URL and the worker fetched from an internal address | per-environment host table inside the adapter, SSRF guard refuses non-allowlisted hosts and IP literals, hook enforces per request |
| 5 | Fake drifted from the provider so tests passed and production rejected numbers | shared validators in `port.py`, identical contract cases for fake and real |
| 6 | Half-configured adapter failed at the 03:00 job, not at start | `select()` validates required settings at construction, `startup.require_healthy` refuses to start |

### Attack this (red team)

Adversaries: an agentic swarm probing the public webhooks; a crew member forging an M-Pesa
confirmation so a trip looks paid; a bot running denial of wallet through OTP; whoever holds a
leaked provider key.

| Vector | Defence in this track |
|---|---|
| Forged C2B confirmation from an arbitrary IP | `verify_origin` fails closed on the client IP the app resolves from Caddy's `X-Real-IP`; the adapter never parses `X-Forwarded-For` chains |
| Confirmation from a real Safaricom IP for a shortcode we do not own, or replayed | `parse` returns `shortcode` and `trans_id`; the app compares the shortcode with the secret path and dedupes on `trans_id` (documented in the request to the app session) |
| Amount grammar games (`1e2`, `100,00`, `-100`, `0`, `100.001`) | strict grammar `^\d{1,12}(\.\d{1,2})?$`, integer cents, zero and negative are `Permanent` |
| SMS delivery report forgery (Africa's Talking does not sign callbacks or publish stable IPs) | secret path compared in constant time; a report can only move a notification whose `provider_id` we issued |
| Premium-rate or international numbers on our bill | only `+254` mobile ranges pass `validate_msisdn` |
| Body stuffing: a long plate or name turning one SMS into ten segments | `validate_body` caps segments (default 3) and rejects control characters |
| Geocoder denial of wallet | cache plus rate limit by default; Google adapter is optional |
| Leaked key | `SecretStr` settings, never logged, health checks do not echo credentials, gitleaks rules exist for Daraja, Africa's Talking and `RADA_*` secrets |

### Test the evidence

| Claim | Grade | Falsifier now in the suite |
|---|---|---|
| Typed error families reduce blast radius | C (pattern, not measured) | a provider outcome that fits no class; one was found (indeterminate) and the class was added |
| Replay tests catch adapter regressions | B for adapter logic, D for provider drift | by design; drift belongs to the canary |
| A fake from day one prevents lock-in | B (pre-mortem 10 is a known pattern) | contract test asserts result dataclasses expose only port fields |
| SSRF is a non-issue because URLs are configuration | B | tests: guard refuses non-allowlisted hosts and IP literals; static test that no adapter takes a URL argument |
| The Safaricom IP list is reliable | D (community and documentation, changes without notice) | overridable setting, observable rejections, quarterly review item in `docs/integrations/daraja.md` |

## Deviations from the hand-off text

1. `Indeterminate` added to the error family (reason above).
2. Daraja's transaction status API is asynchronous (the result arrives on a callback). The
   `PaymentSource` port therefore has `status(trans_id, shortcode) -> PaymentStatus` whose state may
   be `pending` with a `query_ref`, plus `parse_status_result(raw) -> PaymentStatus` for the callback.
   The fake answers synchronously.
3. `PaymentSource.ack_payload(kind, accept, reason)` builds the provider's required HTTP response
   body (Daraja `ResultCode` shapes), so the app never writes a provider shape.
4. `Clock` has `sleep(seconds)` so retry and rate limiting are deterministic in tests.
5. Daraja's `SecurityCredential` for the status query is a pre-encrypted setting
   (`RADA_DARAJA_SECURITY_CREDENTIAL`) produced once by the operator, instead of adding a
   cryptography dependency and distributing Safaricom's certificate.
6. `deploy/docker-compose.nominatim.yml` belongs to track B; its content is handed over in
   `docs/handoffs/requests-to-ops.md` rather than written into `deploy/`.

## Consequences

Positive: a provider swap is a new module plus a cassette and a passing contract; the app never sees
a provider shape; outbound HTTP has one choke point; time is controllable in every adapter test.

Negative: three outcome classes are more to think about than two; hand-written cassettes until
sandbox accounts exist; per-port decorator classes are a little boilerplate.

Neutral: settings grow by about twenty names, all optional with fake defaults.

## Alternatives considered

Direct provider calls with a later extraction (rejected: the fake is needed now anyway). A generic
proxy decorator wrapping any Protocol by `__getattr__` (rejected: untyped, hides the composition
order). Recording with VCR.py (rejected: a dependency for what `httpx.MockTransport` does in forty
lines, and it matches too loosely by default). Two error classes with a `maybe_sent` flag on
`Temporary` (rejected: a flag is easy to ignore; a class is caught or it is not).

## References

- Plan `C:\Users\user\.claude\plans\hey-i-would-like-fluttering-stardust.md` sections 4 (ADR-014), 6.4, 6.5, 6.6, 6.10, 7, 9.2
- `docs/handoffs/tracks-adapters-ops-security.md` section 4
- `docs/integrations/africastalking.md`, `docs/integrations/daraja.md`, `docs/integrations/nominatim.md`
