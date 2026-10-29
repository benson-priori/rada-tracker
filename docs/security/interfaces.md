# Security interfaces other sessions code against

Owner: track C. Everything here is importable today and covered by `tests/identity` and `tests/security`.
Breaking changes ship under a new name; additions are announced in `docs/handoffs/status-security.md`.

## 1. `rada.identity.actor`

```python
from rada.identity.actor import Actor, Kind, Membership
```

`Actor` is a frozen dataclass carried by every authenticated request.

| Field | Type | Meaning |
|---|---|---|
| `user_id` | `UUID` | the principal (`identity.users.id`) |
| `kind` | `"owner_user" \| "technician" \| "staff" \| "support_grant"` | what the principal is acting as |
| `session_id` | `UUID` | the session the token belongs to |
| `tenant_id` | `UUID \| None` | the active tenant (see `tenant_scope`); `None` for staff and technicians |
| `role` | `str \| None` | tenant role (`owner`, `manager`, `viewer`, `member`), staff role (`super`, `ops`, `finance`, `support`) or technician role (`in_house`, `contractor`) |
| `vehicle_scope` | `frozenset[str] \| None` | plates a `member` may see; `None` means every vehicle |
| `memberships` | `tuple[Membership, ...]` | every tenant the user belongs to (`tenant_id`, `role`, `vehicle_scope`) |
| `stepped_up_until` | `datetime \| None` | end of the current step-up grant |
| `cooling_until` | `datetime \| None` | end of the 24 h cooling period after a phone or device change |
| `grant_id` | `UUID \| None` | the support grant a `support_grant` actor acts under |
| `device_id` | `UUID \| None` | the registered mobile device of this session |

Predicates: `actor.can(permission)`, `actor.scoped_to(plate)`, `actor.is_stepped_up(now)`,
`actor.in_cooling(now)`, `actor.permissions` (frozenset). `actor.for_tenant(tenant_id)` returns a copy acting in
another membership or raises `Forbidden("tenant_forbidden")`.

Example (a module function that needs no HTTP):

```python
async def hesabu_for(actor: Actor, day: date) -> list[Row]:
    if not actor.can("payments_view"):
        raise Forbidden(code="permission_denied")
    rows = await db.call("payments.hesabu", actor.user_id, actor.tenant_id, day)
    return [r for r in rows if actor.scoped_to(r["plate"])]
```

## 2. `rada.identity.policy`

```python
from rada.identity.policy import PERMISSIONS, STEP_UP, COOLING, permissions_for, can_add_super_admin
```

| Name | Type | Meaning |
|---|---|---|
| `PERMISSIONS` | `frozenset[str]` | every permission name (the only vocabulary routers may use) |
| `TENANT_ROLES`, `STAFF_ROLES`, `TECHNICIAN_ROLES` | `Mapping[str, frozenset[str]]` | the matrix, role to permissions |
| `SUPPORT_GRANT` | `frozenset[str]` | read-only permissions a support actor holds inside the granted tenant |
| `STEP_UP` | `frozenset[str]` | permissions whose routes must also depend on `requires_step_up` |
| `COOLING` | `frozenset[str]` | permissions blocked during the cooling period |
| `UNSCOPED_ONLY` | `frozenset[str]` | permissions a member with a vehicle scope never holds (`payments_assign`): `Actor.permissions` drops them, and the database refuses the same member with `RD403 permission_denied` |
| `permissions_for(kind, role)` | `frozenset[str]` | the cell of the matrix; raises `ValueError` for an unknown pair |
| `MAX_SUPER_ADMINS` | `int` (2) | enforced by `can_add_super_admin(current_count)` |

Tenant permissions: `alerts_manage audit_view audit_view_own billing_manage cash_record commands_send devices_view
export fleet_view ownership_transfer payment_target_edit payments_assign payments_view phone_change support_grant
team_manage vehicles_edit zones_edit`.
Staff permissions: `audit_view_all customer_billing_edit customer_package_edit customers_edit customers_view
fleet_view_granted inventory_edit inventory_view overview packages_edit packages_view password_change
platform_settings staff_manage technicians_edit technicians_view`. `platform_settings` (super and ops, step-up)
gates the platform's SMS limits and quiet hours (`alerts.sms_budget_set`, `alerts.quiet_hours_set`); billing
rights do not reach them.
Technician permissions: `jobs_execute jobs_mine`.

## 3. `rada.identity.service.Identity`

The facade routers and the app call. Construct once at start-up and put it on `app.state.identity`:

```python
from rada.identity.service import Identity
from rada.identity.pg_store import PgIdentityStore
from rada.adapters.sms import select as select_sms

app.state.identity = Identity(
    store=PgIdentityStore(api_db),
    sms=select_sms(settings()),
    settings=settings(),
)
```

Methods (all `async`, all return plain dataclasses, all raise `RadaError` subclasses):

| Method | Returns | Notes |
|---|---|---|
| `otp_send(phone, ip)` | `OtpSendResult(outcome, send)` | outcome is internal; the HTTP response is always 202; `send` is a coroutine factory the router schedules as a background task |
| `otp_verify(phone, code, client, ip, user_agent, device_id=None, device_secret=None, trusted=False)` | `TokenPair` | 401 `invalid_code`, 429 `too_many_attempts` |
| `staff_login(email, password, ip, user_agent)` | `PendingLogin(login_token)` | always the same timing; 401 `invalid_credentials` |
| `staff_totp(login_token, code, ip, user_agent)` | `TokenPair` | single-use codes |
| `refresh(refresh_token, ip, user_agent, device_secret=None)` | `TokenPair` | rotation with reuse detection |
| `actor_for(access_token, tenant_header, route)` | `Actor \| None` | one store call; audits support-grant reads |
| `step_up_send(actor)` / `step_up(actor, method, code=None, device_secret=None)` | `StepUp(until)` | web: SMS code; mobile: device secret; staff: TOTP |
| `revoke(actor, session_id)` / `revoke_all(actor)` | `None` | |
| `sessions(actor)` | `list[SessionInfo]` | never includes hashes |
| `register_device(actor, name, platform)` | `DeviceRegistration(device_id, device_secret, status)` | secret shown once; `status` is `active`, or `pending` for a technician who already holds an active device (staff approve it before it can sign in) |
| `pin_lockout(actor)` | `None` | revokes every session of the device |
| `support_grant_create(actor)` / `support_grant_end(actor)` | `SupportGrant(id, until)` | owner only, step-up |

Ports it consumes (`rada.identity.ports`): `SmsSender`, `TotpVerifier`, `BreachedPasswordChecker`, `Clock`.
The `rada.adapters.sms` fake and real adapters of track A satisfy `SmsSender` structurally. `rada.identity.testing`
has `FakeSms`, `FakeClock`, `FakeBreachChecker` and `MemoryIdentityStore` for the tests of any session.

## 4. `rada.api.security.deps`

```python
from rada.api.security.deps import current_actor, requires, requires_step_up, requires_no_cooling, tenant_scope, object_or_404, rate_limited, client_ip
```

| Dependency | Use | Failure |
|---|---|---|
| `current_actor` | `actor: Actor = Depends(current_actor)` | 401 `unauthenticated` |
| `requires("vehicles_edit")` | `dependencies=[Depends(requires("vehicles_edit"))]` | 403 `permission_denied` |
| `requires_step_up` | on money, people and access routes | 403 `step_up_required` |
| `requires_no_cooling` | on till change and ownership transfer | 403 `cooling_period` |
| `tenant_scope` | `tenant: UUID = Depends(tenant_scope)`; reads `X-Rada-Tenant` or the single membership | 403 `tenant_required` or `tenant_forbidden` |
| `object_or_404(coro)` | `vehicle = await object_or_404(db.call_one("fleet.vehicle_get", actor.user_id, tenant, vehicle_id))` | 404 `not_found` for a missing or cross-tenant object |
| `rate_limited("api")` | `dependencies=[Depends(rate_limited("api"))]`; classes in `rada.api.security.ratelimit.CLASSES` | 429 `rate_limited` with `Retry-After` |
| budgets | counted inside `current_actor`, one action per authenticated request | 429 `budget_exhausted` |
| `client_ip(request)` | the peer, or `X-Real-IP` when the peer is a trusted proxy | |

Example router:

```python
router = APIRouter(prefix="/vehicles", dependencies=[Depends(rate_limited("api"))])

@router.post("", response_model=VehicleOut, dependencies=[Depends(requires("vehicles_edit"))])
async def create_vehicle(body: VehicleCreate, actor: Actor = Depends(current_actor), tenant: UUID = Depends(tenant_scope)):
    row = await db.call_one("fleet.vehicle_create", actor.user_id, tenant, body.plate, body.model)
    return VehicleOut.model_validate(dict(row))

@router.post("/{vehicle_id}/payment-target", dependencies=[Depends(requires("payment_target_edit")), Depends(requires_step_up), Depends(requires_no_cooling)])
async def set_payment_target(vehicle_id: UUID, body: PaymentTargetSet, actor: Actor = Depends(current_actor), tenant: UUID = Depends(tenant_scope)):
    await object_or_404(db.call_one("fleet.vehicle_get", actor.user_id, tenant, vehicle_id))
    ...
```

## 5. `rada.api.security.models`

`StrictModel` (request base: `extra="forbid"`, strip, bounded strings), `ResponseModel` (`extra="forbid"`),
validated types `PhoneE164`, `Plate`, `OtpCode`, `TotpCode`, `Password`, `Cents`, `ShortText`, `Name`.
Every request model of every router subclasses `StrictModel`; `tests/security/test_models_hardening.py` imports
every subclass found under `rada/api` and asserts the configuration.

## 6. `rada.api.security.app`

```python
from rada.api.security.app import install_security
install_security(app, settings=settings(), identity=app.state.identity)
```

One call registers the error envelope (`errors.py`), the security headers and body cap middleware
(`headers.py`), the request id, the rate limiter and budgets (`ratelimit.py`, `budgets.py`) and mounts the
auth and session routers unchanged. The app session calls it once in `rada/api/main.py` before adding its own
routers.

Routes mounted: `POST /auth/otp/send`, `POST /auth/otp/verify`, `POST /auth/staff/login`, `POST /auth/staff/totp`,
`POST /auth/step-up/send`, `POST /auth/step-up`, `POST /auth/refresh`, `POST /auth/pin/lockout`,
`POST /devices/register`, `GET /sessions`, `DELETE /sessions`, `DELETE /sessions/{session_id}`,
`POST /support-grants`, `DELETE /support-grants/current`, `GET /me`.

Error envelope on every error response:

```json
{"error": {"code": "permission_denied", "status": 403, "request_id": "01J..."}}
```

Validation errors add `"fields": [{"path": "body.phone", "type": "value_error"}]` and never the input.

## 7. `rada.api.security.webhooks`

```python
from rada.api.security.webhooks import webhook_guard
daraja_guard = webhook_guard(name="daraja", secret_for=payments.callback_secret, verify_origin=daraja.verify_origin)

@router.post("/mpesa/c2b/{shortcode}/{secret}", dependencies=[Depends(rate_limited("webhook")), Depends(daraja_guard)])
async def c2b(shortcode: str, body: bytes = Depends(raw_body)) -> dict: ...
```

The guard compares the path secret in constant time, calls the `verify_origin(meta)` of the adapter with the
peer ip and headers, logs a structured reject without the body, and raises 404 `not_found` (secret) or 403
`origin_rejected` (origin). The handler of the app session only persists the raw body and answers.

## 8. `rada.security.detect`

```python
from rada.security.detect import ActionHour, AuthEvent, Detector, MatchStats, OutboxSink, PaymentEvent, RequestEvent, SmsHour

sink = OutboxSink(store)            # store is any object with async security_alert(...), e.g. PgIdentityStore
detector = Detector(sink=sink)
alerts = detector.observe(AuthEvent(at=now, kind="otp_verify", outcome="wrong", principal=str(user_id), ip=ip))
await sink.flush()                  # writes one core.security_alert per alert
```

`Detector` is pure and synchronous: `observe` takes one typed event, returns the alerts it fired and never
blocks. Events are `AuthEvent`, `RequestEvent`, `PaymentEvent`, `MatchStats`, `SmsHour`, `ActionHour`.
`OutboxSink` buffers (bounded, `dropped` counts overflow) and `flush` appends one `security.alert` event per
alert through `core.security_alert`; `ListSink` is the test double. Rules, thresholds and the response
playbook are in `detection.md`. The worker routes `security.alert` events to the developer channel.
