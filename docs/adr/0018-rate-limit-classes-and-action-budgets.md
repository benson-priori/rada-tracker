# ADR-0018: Rate-limit classes, adaptive escalation and per-principal action budgets

## Status

Accepted (track C, 2026-10-16).

## Context

Plan section 7 asks for sliding-window limits per IP, user, tenant and endpoint class, tighter classes on
OTP, login, step-up and webhooks, `Retry-After`, adaptive throttling on bursts of 401, 403 and 404 and on
endpoint fan-out, and a per-principal daily action budget. The main adversary is A1: a swarm that spreads
requests over many addresses and keeps each principal below any single threshold while taking thousands of
actions.

## Decision

1. **Algorithm.** Exact sliding window (a timestamp log per key), identical in the in-memory store used by
   tests and in the `identity.rate_limit_hit` procedure used in production. Fixed windows were rejected for
   the 2x burst at the boundary; token buckets for the harder reasoning about `Retry-After`.
2. **Keys** are opaque strings `class:dimension:value` where phone numbers and emails are hashed with SHA-256
   before they become keys, so stores and logs never carry them.
3. **Classes** (limit per window, dimensions):

   | Class | Limit | Keyed by | Used on |
   |---|---|---|---|
   | `otp_send` | 10 per hour (3 until 2026-12-17), 60 s apart | email | `POST /auth/otp/send` |
   | `otp_send_ip` | 20 per hour | ip | same |
   | `otp_verify` | 10 per 10 minutes | phone, ip | `POST /auth/otp/verify` |
   | `login` | 10 per minute | ip; 5 per 15 minutes per email | `POST /auth/staff/login` |
   | `totp` | 5 per 5 minutes | login token | `POST /auth/staff/totp` |
   | `step_up` | 5 per 5 minutes | session | `POST /auth/step-up`, `/auth/step-up/send` |
   | `refresh` | 30 per hour | session | `POST /auth/refresh` |
   | `lockout` | 5 per hour | device | `POST /auth/pin/lockout` |
   | `webhook` | 600 per minute | ip | Daraja and SMS report endpoints |
   | `export` | 10 per hour | user | CSV exports |
   | `api` | 600 per minute per ip, 300 per minute per user, 3000 per minute per tenant | ip, user, tenant | every other route |

4. **Response.** 429 with `Retry-After` in whole seconds and the envelope code `rate_limited`; no header
   says which dimension tripped. `X-RateLimit-*` headers are not sent (they help an attacker pace itself).
5. **Adaptive escalation.** A per-ip and per-principal signal window of 5 minutes counts 401, 403, 404 and
   429 responses and distinct route templates. Levels: `elevated` (more than 20 failures or 15 templates)
   halves every limit for the key; `high` (more than 50 failures or 30 templates) divides by five and emits a
   `security.alert`; `blocked` (more than 200 failures) answers 429 for 15 minutes. Levels decay with the
   window.
6. **Budgets.** Each authenticated principal may take at most N actions (requests that reach a handler) per
   operating day: owner user 2000, technician 1000, staff 5000, support grant 500 (settings
   `RADA_API_DAILY_BUDGET_*`). At 80 percent an alert is emitted once per day; at 100 percent the API answers
   429 `budget_exhausted` until the next operating day. Staff with `staff_manage` can raise a budget for one
   day through a later admin route. Amended 2026-11-30: reads a screen repeats on a timer go to a named
   pool instead, counted per user apart from that user's own budget. The `live` pool covers the `/live` routes
   (10,000 a day, `RADA_API_DAILY_BUDGET_LIVE_READS`), so a map left open can no longer lock its owner out of
   sign-in and every other screen. The pool keeps its own cap, 80 percent alert and 429.
7. **Failure mode.** When the store is unavailable, auth classes fail closed (429) and the `api` class fails
   open with an alert, so an outage cannot open the OTP endpoint to a flood but also cannot take the product
   down for honest users.
8. **Bounded memory.** The in-memory store keeps at most `RADA_API_RATE_LIMIT_MAX_KEYS` keys with LRU
   eviction and prunes expired timestamps on every hit, so key spraying cannot exhaust the process.

## Alternatives considered

- A Redis-backed limiter: rejected for MVP, one more service on one droplet; the procedure gives the same
  semantics and the rows are pruned by a worker job.
- Caddy rate limiting only: rejected, it cannot key on phone, user or tenant.
- Budgets as a per-tenant quota only: rejected, the Hugging Face case is one principal taking thousands of
  actions, which a tenant quota of ten thousand would not notice.

## Consequences

- Every router must declare a class; `tests/security/test_rate_classes.py` fails for a route without one once
  the application skeleton exists.
- One extra procedure call per request for the budget and up to three for the `api` class; the DB session is
  asked to make `rate_limit_hit` a single statement over an indexed table.

## Fool pass

Challenged: "swarms rotate IPs, per-IP limits are useless" (true, which is why phone, user, tenant and
budget dimensions exist and escalation keys on the principal too); "escalation on 404 lets an attacker lock
out a victim by probing with their token" (an attacker holding the token can do worse; escalation never
revokes, it slows); "fail-open is a bypass" (only for the `api` class, and it alerts). Changed after
challenge: `X-RateLimit-*` headers dropped; keys hashed.
