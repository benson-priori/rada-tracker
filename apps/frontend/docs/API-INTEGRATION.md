# Backend integration contract

## Evidence and change control

The supplied API archive has 15 security HTTP routes. Business modules contain Python models, services and database operations, but business HTTP routers are absent. `contracts/backend.snapshot.json` records the archive digest, reviewed source digests, model fields and actual routes. The inspector parses source without importing or executing it.

`tooling/generate_models.py` generates 25 shared Zod schemas from reviewed annotations. An annotation inventory cannot reproduce every Pydantic constraint, database invariant, projection or serialization decision. Completed OpenAPI and actual endpoint responses are the final integration contract. Preserve nullable fields and JavaScript-safe integers.

`packages/contracts/src/operations.ts` is the business binding map. `confirmed: true` means the route exists in the snapshot. `confirmed: false` means the backend team must confirm its URL, request, response, authorization, pagination and failures. Feature adapters use this map. Auth/session lifecycle paths also appear in their dedicated adapters and are checked against backend evidence.

When the API changes, run the snapshot checker first. Review the diff, update evidence intentionally, regenerate schemas, reconcile bindings and run focused and framework checks. Regeneration alone is not integration acceptance.

## Implemented security endpoints

| Method | Backend path | Frontend use |
| --- | --- | --- |
| POST | `/auth/otp/send` | Generic 202; no account-existence disclosure |
| POST | `/auth/otp/verify` | Owner OTP or enrolled mobile OTP |
| POST | `/auth/refresh` | Rotating refresh; never automatically replayed |
| POST | `/auth/staff/login` | Pending staff login token, held in the BFF cookie |
| POST | `/auth/staff/totp` | Completes staff login |
| POST | `/auth/step-up/send` | Additional-verification boundary; general challenge UI outstanding |
| POST | `/auth/step-up` | API owns grant and expiry |
| POST | `/auth/pin/lockout` | Backend route; local PIN UI not implemented |
| POST | `/devices/register` | Native enrollment bootstrap |
| GET | `/me` | Identity, memberships, permissions, cooling and verification expiry |
| GET | `/sessions` | Session review |
| DELETE | `/sessions/{session_id}` | Revoke one session or finish sign-out |
| DELETE | `/sessions` | Backend route; revoke-all UI not implemented |
| POST | `/support-grants` | Adapter available; support-session UI outstanding |
| DELETE | `/support-grants/current` | Ends support grant |

Access, refresh, device and pending-login credentials are opaque `rada_at_`, `rada_rt_`, `rada_ds_` and `rada_lt_` tokens. They are not JWTs. No client token decoding is used.

The backend generates its own `X-Request-Id`, ignoring an incoming one. BFF logs record both local and upstream references. Responses preserve a safe reference and nested `{ error: { code, status, request_id, fields? } }` envelope. Raw error fields and backend traces are not displayed.

## Web boundary

The browser calls same-origin `/api/auth/*` and `/api/rada/*`. The BFF calls only its configured API origin and allowlisted operations. It forwards an access token and validated `X-Rada-Tenant`; arbitrary browser headers, IP headers, URLs and cookies are not forwarded.

Encrypted HttpOnly cookies hold web credentials. Production cookies use `__Host-`, Secure, SameSite=Strict and Path=/. Browser JavaScript receives no bearer or refresh token. Mutations require exact Origin, the web client header and acceptable Fetch Metadata. Bodies are bounded to 16 KiB with a deadline; repeated query parameters and unexpected fields are rejected.

The API checks membership and permissions on every request. A tenant identifier in navigation or headers never grants access. Links retain the selection; business changes clear private screen state and reload `/me`.

Browser refresh uses a per-origin Web Lock and checks cookie expiry after acquiring it. A module-local promise deduplicates calls in one tab. Browsers without Web Locks require sign-in instead of risking a token race. Writes are not replayed after 401; a read can refresh once and repeat.

## Native enrollment and storage

The backend requires an enrolled device for `client: mobile`. First login follows this sequence:

1. Verify OTP with `client: web` for a bootstrap session.
2. Read `/me` and verify that the account belongs in this app.
3. Register the device name and Android/iOS platform.
4. Save the returned secret and phone identity in SecureStore.
5. Revoke the bootstrap session and clear it locally.
6. Request a fresh OTP and verify with `client: mobile`, `device_id` and `device_secret`.

A replacement technician phone may require staff approval. The UI displays pending status without inventing approval. SecureStore uses device-only, unlocked Keychain accessibility; Android backups are disabled. Refresh includes `X-Device-Secret`. Sign-out stays locally locked until revocation is confirmed.

Native HTTP uses `expo/fetch`. Camera upload uses Expo File and multipart Blob support, rather than browser-only ArrayBuffer assumptions. Temporary camera files are deleted after the attempt; cleanup failure is uncertain and requires a job reload. Camera and foreground location permissions are requested for their actions. No microphone or background-location permission is requested.

## Proposed business bindings

| Area | Proposed route family | Evidence / decision needed |
| --- | --- | --- |
| Fleet | `/fleet/vehicles`, `/fleet/positions/latest`, `/fleet/zones` | Vehicle, VehiclePosition, Zone; stable order and vehicle scope |
| Trips | `/trips` | Trip; timestamp/cursor order and scope |
| Alerts | `/alerts`, `/alerts/{alertId}/acknowledge` | Alert and acknowledgement semantics |
| Payments | `/payments/hesabu`, `/payments/unmatched`, `/payments/vehicles/{vehicleId}/cash-handin` | Hesabu, Payment, CashHandin; operating day and optimistic version |
| Reports | `/reports/fleet-days` | FleetDay; period, ascending order, complete bounded result |
| Install | `/install/requests`, `/install/technicians`, `/install/jobs` and subresources | Assignment, current job, scan, checks, evidence, activation |
| Devices | `/devices` | Admin Device projection; minimize internal fields in HTTP output |
| Billing | `/billing/packages` | Package, including scheduled terms |
| Tenancy / identity | `/tenancy/customers`, `/tenancy/members`, `/identity/staff` | Proposed masked Customer/Member projections; not final API models |
| Audit | `/audit` | Proposed AuditEvent projection; server-owned records |
| Telemetry | `/telemetry/latest` | VehiclePosition projection and bounded page |

Lists use `{ items: [...], next_cursor: string | null }`. Queries support `limit` (1–100), opaque cursor, bounded search/status and report `days` (1–90). Auxiliary tables pass cursors through. Page counts are labelled as page counts, not fleet totals. Latest-position views show up to 100 vehicles. Larger aggregates and exports remain API work.

Reports request a limit matching the period. Apply the period filter before pagination and return ascending days. Missing money is `null`, not zero. Cash entry currently uses and displays the latest report day; confirm that it is the authoritative operating day or supply a dedicated context endpoint before live use.

### Cash entry

GET the current vehicle record with `operating_day`; a missing record returns JSON `null`. The proposed PUT body is:

```json
{
  "operating_day": "2026-10-27",
  "amount_cents": 125000,
  "note": "Cash handed in",
  "version": 3
}
```

`version: null` means create only if absent. Stale versions return 409 without changing the record. Actor and tenant are server-derived, never body fields. The UI prevents duplicate submission, preserves cents and requires a fresh read after conflict or uncertain outcome. Confirm this null/create convention in the completed router.

### Installation

Job GET returns current Job. Checks must return current job evidence with server timestamps and defined latest-per-kind ordering. The UI selects the newest result; an old pass cannot override a later failure. Required kinds are **power, ignition, GPS and SIM**, matching reviewed activation requirements rather than the prototype's simplified checks.

Photo upload uses multipart `file` and `kind=before|after` query; return JobPhoto. Client size is capped at 5 MiB with JPEG/PNG magic checks. The API still needs full decode/pixel limits, metadata removal, authorization, private storage and safe retrieval. Magic bytes alone are not image validation.

Phone evidence sends lat/lon/accuracy without a client-authoritative timestamp. The API checks freshness and tracker correspondence. Activation must atomically recheck assignment, device state, four checks and before/after evidence; then link/activate and apply billing effects. Preserve the reviewed database invariants and idempotent live-job result in the HTTP router.

Uncertain scan, upload, check or activation disables further writes until the job/evidence reload succeeds. No offline write queue or optimistic activation is enabled.

## Live integration acceptance

- Reconcile proposed routes and three proposed read projections with OpenAPI.
- Confirm pagination, ordering, masked fields, nullable money, operating day and 409 semantics.
- Verify tenant/object/function/property authorization, step-up and cooling with representative roles.
- Verify first/replacement device flows, expiry, refresh replay and revocation on browsers and devices.
- Verify uploads, malformed/oversized images, metadata removal, stale telemetry, repeated activation and dependency failures against a disposable API.
- Complete the product workflows still outstanding in the README; read-only office views are not implemented administration.
