# Rada threat model

Owner: track C (security). Last revised 2026-10-16. Scope: the Rada platform as planned in
`C:\Users\user\.claude\plans\hey-i-would-like-fluttering-stardust.md` sections 6.5, 7, 8 and 9.3, and the code
that exists today. This document records only what changes a decision: which controls exist, which the
Fool pass added or changed, and which test enforces each. The detection rules live in `detection.md`,
the per-PR gate in `REVIEW.md`, the client rules in `client-contract.md`.

## 1. Assets, in the order an attacker wants them

| # | Asset | Where | Why it matters |
|---|---|---|---|
| S1 | M-Pesa payment records and the inbox (`payments.*`) | Postgres | Revenue assurance is the product; a forged or hidden payment defeats it |
| S2 | Owner and staff identities, sessions, step-up grants | Postgres `identity.*`, bearer tokens on clients | Account takeover reaches money settings (till, ownership) |
| S3 | Till and paybill configuration (`fleet.vehicle_payment_targets`) | Postgres | Redirects future payments to an attacker |
| S4 | Tracker inventory and the IMEI allowlist | Postgres `devices.*` | Fake positions make fake trips; spoofed devices hide real ones |
| S5 | Provider credentials (Daraja, Africa's Talking, Sentry), database role passwords | `/etc/rada/env`, CI secrets | Denial of wallet, callback forgery, data access |
| S6 | Raw positions and trips per vehicle | Postgres `telemetry.*`, `trips.*` | Location data of real vehicles and crews (privacy, extortion) |
| S7 | The droplet and the deploy path | DigitalOcean, GitHub Actions | Persistence and lateral reach into every other asset |
| S8 | The audit log | Postgres `audit.log` | Forensics; deleting it hides everything above |

## 2. Trust boundaries

| Boundary | Entry point | What is trusted on the other side | Controls (who builds) |
|---|---|---|---|
| B1 Tracker TCP 5027 | `rada/devices/listener.py` | Nothing. Any internet host can connect | IMEI allowlist, ICCID attestation, binary validation, per-IP cap, handshake and idle timeouts, ACK after commit, no business logic in the listener, `rada_listener` role can only ingest (app, DB) |
| B2 Daraja C2B callback | `POST /mpesa/c2b/{shortcode}/{secret}` | Nothing until the secret path and Safaricom source IP both match | Secret per shortcode, source allowlist in the adapter, raw body persisted then 200, nightly `TransactionStatus` reconciliation, `TransID` unique (track A, app, DB; wrapper in `rada/api/security/webhooks.py`) |
| B3 SMS delivery-report webhook | `POST /webhooks/sms/{gateway}/{secret}` | Nothing until secret and origin match | Same wrapper; reports only update `notifications` state |
| B4 HTTP API | Caddy to `rada-api` | Nothing before `current_actor`; after it, the permissions and tenant of the actor, re-checked by the procedure | Opaque sessions, policy matrix, tenant scope header validated against memberships, RLS, rate limits, budgets, strict models, error envelope (track C) |
| B5 CLI over SSH | `radactl` on the droplet as root or `rada` | The SSH key holder | Hardened units, `rada_owner` only in the deploy env, break-glass log, bootstrap actor disabled in week 2 (ops, DB) |
| B6 CI | GitHub Actions | The repository contents and pinned actions | SHA-pinned actions, `permissions: contents: read`, gitleaks, pip-audit, SBOM, no `${{ github.event.* }}` in `run:` (ops; asserted by `tests/security/test_supply_chain.py`) |
| B7 Droplet | systemd units, Caddy, egress | The host | Unit sandboxing, `0600` env file, egress allowlist (ops), per-process DB roles (DB) |
| B8 Database | three process roles | Only the procedures each role may execute | EXECUTE-only grants, `security definer` with membership asserted inside, RLS, immutable audit (DB) |

## 3. Adversaries and MITRE ATT&CK mapping

| Id | Adversary | Goal | ATT&CK techniques that matter here | Primary controls |
|---|---|---|---|---|
| A1 | Automated large-scale scanning (agentic swarm) | Any foothold, then latent access and chained services | T1595 Active Scanning, T1190 Exploit Public-Facing Application, T1110.003/.004 Spraying and Credential Stuffing, T1078 Valid Accounts, T1195.001 Compromise Software Dependencies, T1199 Trusted Relationship (webhooks), T1059 Command and Scripting Interpreter (remote loaders), T1221 Template Injection, T1552.001 Credentials in Files, T1071.001 Web C2, T1041 Exfiltration over C2 | Minimal surface, uniform responses, rate classes with adaptive escalation, per-principal daily budgets, opaque sessions, no template rendering of user strings, pinned supply chain, egress allowlist, detection rules D1 to D9 |
| A2 | Crew or conductor with physical access to tracker and till phone | Hide leakage | T1565.001 Stored Data Manipulation (forged callbacks), T1499 Endpoint DoS (unplug, jamming), T1200 Hardware Additions (swapped SIM or tracker) | Callback origin and reconciliation, ICCID attestation, power, unplug, jamming and silence alerts, duplicate-session event |
| A3 | Ex-staff or contractor with stale credentials | Read or alter customer data | T1078.002 Domain Accounts (stale), T1530 Data from Cloud Storage | Deactivate equals revoke all, 15 min staff idle and 12 h absolute session, one device per technician, support grants expire in 24 h |
| A4 | Fraudulent manager colluding with crew | Mask leakage inside the tenant | T1565.001 Stored Data Manipulation (cash handins, manual assignment), T1036 Masquerading | Cash shown apart from M-Pesa, every adjustment audited and visible to the owner, assignment refused when the vehicle was not on a trip |
| A5 | Opportunist abusing SMS and OTP cost | Denial of wallet | T1499 Endpoint DoS, T1110 Brute Force | Per-phone (3 per hour) and per-IP OTP limits, no SMS to unknown numbers, global SMS budget breaker, volume anomaly pause |
| A6 | SIM-swap attacker targeting an owner | Take the account, change the till, transfer ownership | T1111 Multi-Factor Authentication Interception (SIM swap), T1078 Valid Accounts | Step-up bound to the session, 24 h cooling period after phone or device change, new-device signal to the old number, support identity check for transfers |

## 4. The automated large-scale scanning case

What the Hugging Face (July 2026) and Anthropic (September 2025) write-ups describe, reduced to what applies to a
two-process API on one droplet: continuous recon of every exposed path; credential stuffing and spraying at low
per-account rates; exploitation of any dependency CVE within days of disclosure; chaining a weak service (a
webhook, a dataset loader, a template engine) into a stronger one; long latent access using valid credentials;
thousands of logged, individually unremarkable actions; remote code loaders fetched over egress; template
injection where user strings reach a renderer. The table lists each step, the control that stops or exposes it,
and the artefact that proves the control exists.

| Swarm step | Control | Proof |
|---|---|---|
| Recon of paths and versions | `/docs`, `/redoc`, `/openapi.json`, `/metrics` answer 404 at Caddy; API sends no `Server` header; 404 and 401 bodies are identical envelopes | `tests/security/test_caddy_headers.py`, `test_errors_envelope.py` |
| Stuffing and spraying against OTP and staff login | OTP only for owners and technicians (no passwords to stuff); staff password plus TOTP; per-IP, per-phone, per-email classes; uniform 401 and uniform timing; D1 brute force and D2 spraying rules | `test_auth_routes.py`, `test_ratelimit.py`, `tests/security/test_detect.py` |
| Dependency CVE | `pip-audit --strict` in CI, SBOM per release, hashed lockfile and `--no-index` the only install path in `deploy.sh` | `test_supply_chain.py` |
| Chaining a weak service | Webhooks verify secret path and provider origin before any parsing; adapters never follow redirects, never take URLs from requests; no module calls the procedures of another module | `test_webhooks.py`, `test_ssrf_guard.py` |
| Latent access with valid credentials | Opaque tokens, 15 min access, rotating refresh with reuse detection, idle and absolute lifetimes, sessions listable and revocable everywhere, new-device signal | `tests/identity/test_sessions.py` |
| Thousands of actions | Per-principal daily action budget (owner 2000, technician 1000, staff 5000, support grant 500) with an alert at 80 percent and a block at 100 percent; D9 action-rate baseline | `test_budgets.py`, `test_detect.py` |
| Remote loaders over egress | Egress allowlist on the droplet (ops); no `exec`, `eval`, `pickle` or template rendering of user input in `rada/` | `test_supply_chain.py` |
| Template injection | SMS templates are f-strings over validated fields only; no Jinja or `str.format` on user strings; strict request models | `test_models_hardening.py`, `test_supply_chain.py` |

## 5. Fool pass: what was challenged and what changed

Run on 2026-10-16 against plan sections 6.5 and 7 in the "find the failure modes" and "attack this" modes with A1
as the main profile. Three failure narratives and nine ranked attack vectors produced the deltas below. Each delta
is a control that now exists or a request filed with its owner; the test column is the permanent assertion.

### Failure narratives (pre-mortem, April 2027)

1. **The lock that told them who we are.** A swarm posts five wrong OTP codes to ten thousand Kenyan numbers.
   Registered numbers answer "locked", unregistered ones "invalid"; the swarm now has our customer list and
   phones them as "Rada support". Root cause: the lockout was keyed on the user row, not on the phone string.
2. **The refresh token that never died.** A stolen mobile refresh token kept minting access tokens for 90 days
   because rotation issued a new refresh token but still honoured the old one; the session list of the owner
   showed one device. Root cause: no reuse detection, no family revocation.
3. **The limiter that ran out of memory.** The in-process sliding-window store kept one deque per key; a swarm
   hit the API with ten million distinct spoofed `X-Real-IP` values and the API process hit `MemoryMax` and
   restarted every four minutes, which also reset every honest counter. Root cause: the client IP was read from
   a header any client could set, and the store was unbounded.

### Deltas

| # | Delta | Owner | Status | Test |
|---|---|---|---|---|
| 1 | OTP wrong-attempt counter and 30-minute lock are keyed on the phone string whether or not a user exists; `otp/verify` answers `too_many_attempts` identically for both | DB (`otp_verify`), track C | requested, implemented in memory store | `tests/security/test_auth_routes.py` |
| 2 | Refresh rotation keeps the previous hash; presenting it again revokes the whole session (reuse detection) | DB (`session_refresh`), track C | requested, implemented in memory store | `tests/identity/test_sessions.py` |
| 3 | Client IP comes from `X-Real-IP` only when the peer is in `RADA_API_TRUSTED_PROXIES`; the rate-limit store is bounded (`RADA_API_RATE_LIMIT_MAX_KEYS`, LRU eviction) | track C | done | `tests/security/test_ratelimit.py` |
| 4 | `Db._run` interpolates the procedure name into SQL without calling `fn_name_ok`; defence in depth is to validate it | app (`rada/core/db.py`) | requested | `tests/security/test_db_call_identifier.py` (xfail until fixed) |
| 5 | `deploy/deploy.sh` falls back to an unhashed `pip install` when `requirements.lock` is missing or fails; the fallback must be removed | ops | done 2026-10-16 (hashed lockfile plus `--no-index` only) | `tests/security/test_supply_chain.py` |
| 6 | Staff login runs Argon2 verification against a fixed dummy hash when the email is unknown so timing does not reveal accounts | track C | done | `tests/identity/test_staff.py` |
| 7 | Sessions carry an absolute lifetime next to the idle timeout (web trusted 30 d, web untrusted 12 h, mobile 90 d, staff 12 h) and step-up grants are bound to the session id | track C, DB | done, requested | `tests/identity/test_sessions.py` |
| 8 | Support-grant reads are audited by `current_actor`, not by each handler | track C | done | `tests/security/test_auth_routes.py` |
| 9 | The active tenant is a request header validated against the memberships of the session; a header naming a tenant the user is not in gives 403 `tenant_forbidden` and the procedure re-checks | track C, DB | done | `tests/security/test_bola_404.py` |
| 10 | TOTP codes are single use: the last accepted counter is stored and a replay inside the 30 s window is refused | track C, DB | done, requested | `tests/identity/test_staff.py` |
| 11 | Validation errors never echo the input value; the envelope carries field path and error type only | track C | done | `tests/security/test_errors_envelope.py` |
| 12 | The API enforces its own body cap (`RADA_API_BODY_MAX_BYTES`, 256 KiB) so local and test runs match Caddy | track C | done | `tests/security/test_headers.py` |
| 13 | `otp/send` performs the SMS send after the response is scheduled (background task) so timing is uniform for registered and unknown numbers | track C | done | `tests/security/test_auth_routes.py` |
| 14 | Mobile refresh requires the device secret issued at registration (`X-Device-Secret`), so a leaked refresh token alone is useless | track C, DB | done, requested | `tests/identity/test_sessions.py` |
| 15 | Revoke-all also drops step-up grants and pending staff login tokens | track C | done | `tests/identity/test_sessions.py` |
| 16 | Webhook secret comparison is constant time and rejects are logged without the body | track C | done | `tests/security/test_webhooks.py` |
| 17 | Two super admins maximum is enforced in `policy.py` and requested as a DB constraint | track C, DB | done, requested | `tests/security/test_policy_matrix.py` |
| 18 | A per-principal daily action budget exists from day one, not in week 6 | track C | done | `tests/security/test_budgets.py` |

### Red-team vectors still open (ranked)

| # | Vector | Who | L | I | Decision |
|---|---|---|---|---|---|
| 1 | Safaricom IP allowlist drift lets a forged callback through for a shortcode whose secret leaked | A2/A4 | M | H | Reconciliation job is the real control; the secret path is rotated per shortcode by Ops; alert D5 on duplicate `TransID` and on callbacks from outside the allowlist |
| 2 | A compromised `rada_api` process reads every tenant through staff procedures | A1 | L | H | Accepted for MVP: the API role must hold staff procedures. Mitigations: egress allowlist, budget on staff actors, D9 baseline on the call rate of the API role (ops metric) |
| 3 | Mobile device secret extracted from a rooted phone | A2/A6 | L | M | Accepted: the client contract requires Keystore; a stolen phone is covered by owner-side revoke-all |
| 4 | SMS delivery-report webhook has no signature; origin by IP only | A1 | M | L | Reports can only move `notifications` state; wrapper logs rejects; revisit when the adapter documents a signature |

## 6. Controls by surface and the test that proves each

| Surface | Control | Test |
|---|---|---|
| Device TCP | unknown IMEI gets `0x00` and no row; replay creates no second row; bad CRC dropped; per-IP cap; slow handshake dropped; store failure means no ACK | `tests/devices/test_listener.py` (app), `tests/security/test_listener_abuse.py` |
| HTTP API | opaque sessions, uniform 401, policy matrix, tenant scope, `object_or_404`, strict models, rate classes, budgets, headers, envelope | `tests/security/test_policy_matrix.py`, `test_auth_routes.py`, `test_function_level.py`, `test_bola_404.py`, `test_models_hardening.py`, `test_ratelimit.py`, `test_budgets.py`, `test_headers.py`, `test_errors_envelope.py` |
| Money | `TransID` unique, locked assignment, forged callback rejected, negative amounts rejected, reversal re-flags once | `tests/security/test_money.py` (grows with `rada/payments`) |
| Database | process roles hold no table privileges; forged `p_tenant` returns `not_a_member`; wrong role fails with 42501 | `tests/test_core_db.py` (app), `tests/security/test_db_layer.py` |
| Supply chain | pinned actions, no event interpolation, gitleaks rules, hashed install, no dynamic code loading | `tests/security/test_supply_chain.py` |
| Secrets | no secret setting has a default; `.env` ignored; `env.example` has empty values | `tests/security/test_settings_secrets.py` |
| Edge | Caddy headers, hidden paths, body cap | `tests/security/test_caddy_headers.py` |

## 7. Residual risks and open decisions

- Impossible-travel detection needs a GeoIP source; until one exists D3 is a new-country rule over a per-request
  country header that Caddy does not yet set. Request filed with ops.
- The `rada_api` role can read every tenant through staff procedures (vector 2 above). Splitting staff procedures
  into a fourth role is a post-MVP decision.
- Break-glass use of `rada_owner` is logged by the runbook of the DB session, not by code.

## 8. Decisions, 2026-10-23

| # | Decision | Why | Enforced by |
|---|---|---|---|
| S2 | Unmatched payments are seen and hand-assigned only by owners and managers with no vehicle scope (user decision). Conductors, drivers (`member`) and viewers never held `payments_assign`. | Hand assignment can move a fare onto an unpaid trip and so suppress a no-payment alert (A4); the user keeps that power with whoever sees the whole fleet. | `policy.UNSCOPED_ONLY` and `Actor.permissions` (`tests/security/test_policy_matrix.py::test_a_vehicle_scoped_manager_cannot_reach_unmatched_money`); in SQL, `RD403 permission_denied` from `payments.unmatched_list` and `assign_unmatched` (requested of db) |
| S3 | `alerts.sms_budget_set` and `alerts.quiet_hours_set` take a dedicated staff permission, `platform_settings` (super, ops, step-up), not `customer_billing_edit`; `tenant_cap_set` stays on `customers_edit`. | A name means one thing: billing rights must not include zeroing the SMS budget or widening quiet hours, either of which silences every owner's notices. | the matrix test, once db seeds it (requested in one batch with `policy.py`) |
| S4 | OTP may use at most 80 % of the day's SMS cents and messages, so notices keep a floor (user decision, supersedes "no ceiling for now"); ops pages at 50 %. Per-prefix OTP limits are declined. | Per-phone limits do not bound the total: 3 an hour over R registered numbers is 3R an hour, which empties the day in minutes and silences tamper and no-payment notices (A2, A4, A5). We SMS only registered numbers, so a flood cannot walk a prefix, and a prefix limit would throttle our own users first. | refusal `otp_share` in `alerts.sms_budget_reserve` (db migration 0028, in two steps: seeded 100, which is off, until step 2 seeds 80 once adapters, app and ops pass the share); alert 34 (`rada/ops/sms_budget.py`, `tests/ops/test_sms_budget.py`) |
| S5 | A transaction conflict (`DbBusy`) answers `503 unavailable` with `Retry-After: 1`; other 503s keep 30 s. | The conflict rolled back, so an early retry is safe and usually succeeds; a database that is down must not be hammered. | `tests/security/test_errors_envelope.py` |
