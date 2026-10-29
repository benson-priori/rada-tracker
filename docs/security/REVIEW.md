# Security review gate for every PR

Every session applies this list to every change before calling it done. Items are numbered so a test can cite
the one it enforces (`# enforces R3.2`). A change is not mergeable with an unchecked item unless the PR says why.
The threat model (`threat-model.md`) explains the adversaries; this file only says what to check.

## R1 Input at the edge

- [ ] R1.1 Every request body is a `StrictModel` subclass (`rada.api.security.models`): `extra="forbid"`,
      whitespace stripped, lengths bounded. Unknown fields answer 400 `invalid`.
- [ ] R1.2 Phones are `PhoneE164`, plates are `Plate`, codes are `OtpCode` or `TotpCode`, money is `Cents`
      (non-negative integer), ids are `UUID`. No free-text field reaches a procedure unbounded.
- [ ] R1.3 Fields the server owns (`role`, `tenant_id`, `user_id`, `status`, `amount`, `created_at`) are never
      request fields on update models; a model that needs them is a separate staff model behind `requires`.
- [ ] R1.4 Path and query parameters are typed (`UUID`, bounded `int`, `date`); no `str` id parameters.
- [ ] R1.5 Response models are explicit and `extra="forbid"`; no procedure row is returned as-is.
- [ ] R1.6 Nothing user-controlled is rendered by a template engine or passed to `str.format`, `eval`, `exec`,
      `pickle`, `subprocess` or an outbound URL.

## R2 Authentication and sessions

- [ ] R2.1 Every router depends on `current_actor` except the auth, webhook and health routers.
- [ ] R2.2 Failure responses are uniform: 401 `unauthenticated` for a missing, malformed, expired or revoked
      token; 401 `invalid_credentials` for any wrong login input; 429 `too_many_attempts` for a lock.
- [ ] R2.3 Tokens travel only in the `Authorization: Bearer` header (never in URLs, cookies or bodies except
      the issuing response) and responses carry `Cache-Control: no-store`.
- [ ] R2.4 A route that changes money, people or access depends on `requires_step_up`; a route that changes the
      till or ownership also depends on `requires_no_cooling`.
- [ ] R2.5 Logout, member removal, staff deactivation, technician suspension and phone change call
      `sessions_revoke_all`; the test proves the old token answers 401 afterwards.

## R3 Authorization

- [ ] R3.1 Every route declares `requires("<permission>")` with a name from `rada.identity.policy.PERMISSIONS`;
      no role checks inline.
- [ ] R3.2 Every object route (GET, PUT, PATCH, DELETE, nested and batch) loads the object through
      `object_or_404` so a cross-tenant id is indistinguishable from a missing one.
- [ ] R3.3 Tenant-scoped procedures receive `actor.user_id` and `actor.tenant_id` from `tenant_scope`, never
      a tenant from the body or path.
- [ ] R3.4 Member-role users are filtered by `actor.scoped_to(plate)` on reads and refused on writes outside
      their scope; the procedure applies the same scope.
- [ ] R3.5 Staff routes live under `/office` and are also gated by permission, so a path trick does not help.
- [ ] R3.6 A new permission is added to `policy.py`, to the DB seed request and to the matrix test in the same PR.

## R4 Abuse limits

- [ ] R4.1 The route is in a rate class (`rate_limited("api")` at least); auth, OTP, step-up, export and
      webhook routes use their tighter class.
- [ ] R4.2 Responses on limit are 429 with `Retry-After` and code `rate_limited`; nothing else is revealed.
- [ ] R4.3 Actions that cost money (SMS, geocoding) go through the budget breaker of their port.
- [ ] R4.4 Pagination has a server maximum (`limit` clamped) and exports are limited per hour.

## R5 Money and concurrency

- [ ] R5.1 The server computes every amount; a client never sends a total or a price.
- [ ] R5.2 Idempotency keys exist for every external effect (`TransID`, SMS idempotency key, outbox event ids).
- [ ] R5.3 Check-then-act on money or state goes through a procedure that locks (`select ... for update`) or a
      unique key; the Python side never decides a race.
- [ ] R5.4 Negative, zero and oversized amounts are rejected by the model and by the procedure.
- [ ] R5.5 Every adjustment (cash handin, manual assignment, reversal) writes an audit row the owner can see.

## R6 Secrets and configuration

- [ ] R6.1 A new secret is a `SecretStr | None` field in `rada/core/settings.py` with no default, documented in
      `deploy/env.example` with an empty value, and matched by a rule in `.gitleaks.toml`.
- [ ] R6.2 No secret, hostname, phone number or real plate appears in tests, fixtures, docs or logs.
- [ ] R6.3 Secrets are compared with `hmac.compare_digest` and hashed before storage (session tokens, OTP codes,
      device secrets, webhook secrets never stored in clear).

## R7 Outbound requests

- [ ] R7.1 Every outbound HTTP call goes through `rada/adapters/http.py` (fixed base URL, allowlisted host,
      no redirects, no environment proxy, timeouts). No `httpx` or `urllib` elsewhere.
- [ ] R7.2 No URL is built from request data; webhooks are registered from settings, not from client input.

## R8 Logging and privacy

- [ ] R8.1 Logs carry ids (actor, tenant, session, request id) and codes, never phone numbers, codes, tokens,
      bodies or plates in clear. Phones are logged as the last three digits at most.
- [ ] R8.2 Auth outcomes, 403, 404, 429 and money events are logged as structured events with the actor and the
      object id, so `rada/security/detect.py` can consume them.
- [ ] R8.3 Exceptions reach Sentry with the request id only; the client receives the envelope.

## R9 Tests added in the same PR

- [ ] R9.1 Each new object route is added to the BOLA matrix in `tests/security/test_bola_404.py`.
- [ ] R9.2 Each new staff route is added to the function-level matrix in `tests/security/test_function_level.py`.
- [ ] R9.3 Each new request model has an unknown-field test and a server-owned-field test.
- [ ] R9.4 Each new rate class or budget has a limit test with `Retry-After` asserted.
- [ ] R9.5 Each new procedure the route calls has the pgTAP cases listed in `db/REVIEW.md`.

## R10 Supply chain and deploy

- [ ] R10.1 New dependencies are added to `pyproject.toml` with a lower bound and appear in the hashed lockfile;
      `pip-audit` is green.
- [ ] R10.2 Workflow changes keep every action SHA-pinned and keep `${{ github.event.* }}` out of `run:`.
- [ ] R10.3 Deploy scripts never fall back to an unverified install path.
