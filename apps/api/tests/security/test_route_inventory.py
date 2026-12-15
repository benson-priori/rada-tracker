"""The production route set, built as `run_api` serves it: `create_app` plus the health router. Every route proves
its caller (a session, or a webhook's own guard) unless it is a reviewed public entry, every route but the probes is
rate limited by address, every signed-in route names its permission unless it acts only on the caller's own data,
and every mutation is classified for step-up. A new route fails here until its line is added and security has read
it."""

import secrets

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import SecretStr

from rada.api.app import create_app
from rada.identity.testing import FakeSms
from rada.ops.health import Health, router
from tests.identity.conftest import settings_for_tests

PUBLIC = {
    ("POST", "/auth/otp/send"),
    ("POST", "/auth/otp/verify"),
    ("POST", "/auth/staff/login"),
    ("POST", "/auth/staff/login/resend"),
    ("POST", "/auth/staff/totp"),
    ("POST", "/auth/staff/password-link/check"),
    ("POST", "/auth/staff/password-link/redeem"),
    ("POST", "/auth/refresh"),
    ("POST", "/auth/pin/lockout"),
    ("POST", "/auth/pin/verify"),
    ("POST", "/auth/pin/reset"),
    ("GET", "/healthz"),
    ("GET", "/readyz"),
}
PROBES = {("GET", "/healthz"), ("GET", "/readyz")}
OWN = {
    ("GET", "/me"),
    ("GET", "/me/profile"),
    ("GET", "/sessions"),
    ("DELETE", "/sessions"),
    ("DELETE", "/sessions/{session_id}"),
    ("POST", "/auth/step-up/send"),
    ("POST", "/auth/step-up"),
    ("POST", "/devices/register"),
    ("POST", "/invites/accept"),
    ("GET", "/me/ownership-transfers"),
    ("POST", "/me/ownership-transfers/{transfer_id}/accept"),
    ("DELETE", "/me/ownership-transfers/{transfer_id}"),
    ("PUT", "/me/push-token"),
    ("DELETE", "/me/push-token"),
    ("GET", "/me/pin"),
    ("PUT", "/me/pin"),
    ("GET", "/me/deletion-request"),
    ("POST", "/me/deletion-request"),
}
STEP_UP = {
    ("POST", "/alerts/{alert_id}/acknowledge"): "never",
    ("POST", "/auth/otp/send"): "never",
    ("POST", "/auth/otp/verify"): "never",
    ("POST", "/auth/staff/login"): "never",
    ("POST", "/auth/staff/login/resend"): "never",
    ("POST", "/auth/staff/totp"): "never",
    ("POST", "/auth/staff/password-link/check"): "never",
    ("POST", "/auth/staff/password-link/redeem"): "never",
    ("POST", "/auth/step-up/send"): "never",
    ("POST", "/auth/step-up"): "never",
    ("POST", "/auth/refresh"): "never",
    ("POST", "/auth/pin/lockout"): "never",
    ("POST", "/auth/pin/verify"): "never",
    ("POST", "/auth/pin/reset"): "never",
    ("PUT", "/me/pin"): "never",
    ("POST", "/devices/register"): "never",
    ("PUT", "/me/push-token"): "never",
    ("DELETE", "/me/push-token"): "never",
    ("DELETE", "/sessions"): "never",
    ("DELETE", "/sessions/{session_id}"): "never",
    ("POST", "/me/phone"): "required",
    ("POST", "/me/phone/verify"): "never",
    ("POST", "/support-grants"): "required",
    ("DELETE", "/support-grants/current"): "never",
    ("POST", "/staff/users"): "by_kind",
    ("POST", "/staff/users/{user_id}/status"): "required",
    ("PUT", "/staff/users/{user_id}/role"): "required",
    ("POST", "/staff/users/{user_id}/roles"): "required",
    ("PUT", "/staff/users/{user_id}/alert-phone"): "required",
    ("POST", "/staff/users/{user_id}/password-link"): "required",
    ("PUT", "/staff/alert-rules"): "required",
    ("PUT", "/me/alert-preferences"): "never",
    ("POST", "/staff/fleets"): "never",
    ("POST", "/staff/fleets/{tenant_id}/status"): "required",
    ("PATCH", "/staff/fleets/{tenant_id}"): "required",
    ("PUT", "/team/members/{user_id}"): "required",
    ("DELETE", "/team/members/{user_id}"): "required",
    ("POST", "/team/invites"): "required",
    ("DELETE", "/team/invites/{invite_id}"): "never",
    ("POST", "/invites/accept"): "never",
    ("POST", "/fleet/ownership-transfers"): "required",
    ("DELETE", "/fleet/ownership-transfers/{transfer_id}"): "never",
    ("POST", "/me/ownership-transfers/{transfer_id}/accept"): "required",
    ("DELETE", "/me/ownership-transfers/{transfer_id}"): "never",
    ("POST", "/staff/ownership-transfers/{transfer_id}/confirm"): "required",
    ("DELETE", "/staff/ownership-transfers/{transfer_id}"): "never",
    ("POST", "/fleet/vehicles"): "never",
    ("PATCH", "/fleet/vehicles/{vehicle_id}"): "never",
    ("POST", "/fleet/vehicles/{vehicle_id}/status"): "required",
    ("PUT", "/fleet/vehicles/{vehicle_id}/tracker"): "required",
    ("DELETE", "/fleet/vehicles/{vehicle_id}/tracker"): "required",
    ("PUT", "/fleet/vehicles/{vehicle_id}/members"): "required",
    ("POST", "/staff/vehicles/{vehicle_id}/reassign"): "required",
    ("POST", "/fleet/zones"): "required",
    ("PUT", "/fleet/zones/{zone_id}/names"): "required",
    ("POST", "/fleet/zones/draft"): "never",
    ("POST", "/fleet/zones/draft/zones"): "never",
    ("PUT", "/fleet/zones/draft/zones/{zone_id}"): "never",
    ("DELETE", "/fleet/zones/draft/zones/{zone_id}"): "never",
    ("POST", "/fleet/zones/draft/publish"): "required",
    ("POST", "/fleet/stage-suggestions"): "never",
    ("POST", "/fleet/stage-suggestions/{suggestion_id}/withdraw"): "never",
    ("POST", "/staff/stage-suggestions/{suggestion_id}/approve"): "never",
    ("POST", "/staff/stage-suggestions/{suggestion_id}/reject"): "never",
    ("POST", "/staff/stages"): "never",
    ("PUT", "/staff/stages/{stage_id}"): "never",
    ("POST", "/staff/stages/{stage_id}/status"): "never",
    ("PUT", "/staff/stage-settings"): "required",
    ("POST", "/staff/devices"): "never",
    ("POST", "/staff/devices/{imei}/assign"): "never",
    ("POST", "/staff/devices/{imei}/commissioned"): "never",
    ("POST", "/staff/devices/{imei}/quarantine/clear"): "required",
    ("POST", "/staff/technician-phones/{device_id}/approve"): "required",
    ("POST", "/staff/technician-phones/{device_id}/decline"): "required",
    ("PUT", "/staff/technician-phones/{user_id}/auto-approve"): "required",
    ("DELETE", "/staff/technician-phones/{user_id}/auto-approve"): "required",
    ("POST", "/me/deletion-request"): "required",
    ("POST", "/staff/deletion-requests/{request_id}/complete"): "required",
    ("POST", "/staff/deletion-requests/{request_id}/decline"): "required",
    ("POST", "/payments/{payment_id}/assign"): "never",
    ("PUT", "/payments/vehicles/{vehicle_id}/cash-handin"): "never",
    ("PUT", "/staff/sms-wordings/{key}"): "required",
    ("POST", "/staff/sms-wordings/{key}/revert"): "required",
    ("PATCH", "/staff/engine-thresholds"): "required",
    ("PATCH", "/staff/noise-visibility"): "never",
    ("PATCH", "/staff/noise-visibility/fleets/{tenant_id}"): "never",
    ("PUT", "/fleet/noise-runs/visibility"): "never",
    ("POST", "/jobs/{job_id}/scan"): "never",
    ("POST", "/jobs/{job_id}/identify"): "never",
    ("POST", "/jobs/{job_id}/checks/{kind}/begin"): "never",
    ("POST", "/jobs/{job_id}/checks/{kind}"): "never",
    ("POST", "/jobs/{job_id}/photos"): "never",
    ("POST", "/jobs/{job_id}/activate"): "required",
    ("POST", "/jobs/{job_id}/return"): "never",
    ("POST", "/staff/jobs/{job_id}/return"): "never",
    ("POST", "/payments/c2b/{shortcode}/{secret}"): "never",
    ("POST", "/payments/c2b/{shortcode}/{secret}/validate"): "never",
    ("POST", "/payments/billing/{shortcode}/{secret}"): "never",
    ("POST", "/payments/billing/{shortcode}/{secret}/validate"): "never",
    ("POST", "/payments/status/result/{secret}"): "never",
    ("POST", "/payments/status/timeout/{secret}"): "never",
    ("POST", "/payments/pull/{secret}"): "never",
}
"""`required` is the `requires_step_up` dependency; `by_kind` is decided in the route from the body and proved in
`tests/api`; `never` has neither."""
READS = {"GET", "HEAD", "OPTIONS"}
NOT_PERMISSIONS = {"requires_step_up", "requires_no_cooling"}
FIX = "add its line in tests/security/test_route_inventory.py and ask security to read it"


def calls(dependant: Dependant) -> set[str]:
    found: set[str] = set()
    for d in dependant.dependencies:
        found.add(getattr(d.call, "__name__", ""))
        found |= calls(d)
    return found


def production_app() -> FastAPI:
    daraja = {
        "payment_sources": ["daraja"],
        "daraja_consumer_key": SecretStr(secrets.token_hex(16)),
        "daraja_consumer_secret": SecretStr(secrets.token_hex(16)),
    }
    s = settings_for_tests().model_copy(update=daraja)
    app = create_app(s, object(), otp_sms=FakeSms(), notice_sms=FakeSms())
    app.include_router(router(Health("api")))
    return app


ROUTES = {
    (method, route.path): calls(route.dependant)
    for route in iter_route_contexts(production_app().routes)
    if isinstance(route.original_route, APIRoute)
    for method in route.methods
}


def proves_caller(names: set[str]) -> bool:
    return "current_actor" in names or any(n.startswith("webhook_guard_") for n in names)


def test_the_tables_name_only_routes_that_exist():
    assert len(ROUTES) >= len(STEP_UP), "routes not discovered: included routers are lazy since FastAPI 0.14x"
    for table in (PUBLIC, PROBES, OWN, set(STEP_UP)):
        assert not table - set(ROUTES), sorted(table - set(ROUTES))


def test_every_route_proves_its_caller_unless_it_is_a_reviewed_public_entry():
    open_routes = {r for r, names in ROUTES.items() if not proves_caller(names)}
    assert open_routes - PUBLIC == set(), f"a route with no caller check; {FIX}: {sorted(open_routes - PUBLIC)}"
    assert PUBLIC - open_routes == set(), f"listed as public but checks a session: {sorted(PUBLIC - open_routes)}"


def test_every_route_but_the_probes_is_rate_limited_by_address():
    unlimited = {r for r, names in ROUTES.items() if not any(n.startswith("rate_limited_") for n in names)}
    assert unlimited == PROBES, f"unlimited routes other than the probes: {sorted(unlimited - PROBES)}"


def test_a_provider_callback_is_limited_only_by_the_webhook_class():
    callbacks = {r: names for r, names in ROUTES.items() if any(n.startswith("webhook_guard_") for n in names)}
    assert len(callbacks) >= 7, f"the Daraja callbacks are not mounted, so this proves nothing: {sorted(callbacks)}"
    wrong = {
        r
        for r, names in callbacks.items()
        if {n for n in names if n.startswith("rate_limited_")} != {"rate_limited_webhook"}
    }
    assert wrong == set(), f"a callback under another class answers a provider's burst with 429: {sorted(wrong)}"


def test_every_signed_in_route_names_its_permission_unless_it_acts_on_the_callers_own_data():
    unnamed = {
        r
        for r, names in ROUTES.items()
        if "current_actor" in names and not any(n.startswith("requires_") and n not in NOT_PERMISSIONS for n in names)
    }
    assert unnamed - OWN == set(), f"a signed-in route with no permission; {FIX}: {sorted(unnamed - OWN)}"


def test_every_mutation_is_classified_for_step_up_and_the_class_holds():
    mutations = {r for r in ROUTES if r[0] not in READS}
    assert mutations - set(STEP_UP) == set(), f"an unclassified mutation; {FIX}: {sorted(mutations - set(STEP_UP))}"
    wrong = {r: mode for r, mode in STEP_UP.items() if ("requires_step_up" in ROUTES[r]) != (mode == "required")}
    assert wrong == {}, wrong


def test_the_api_publishes_no_schema_or_docs():
    app = production_app()
    assert (app.openapi_url, app.docs_url, app.redoc_url) == (None, None, None)
    paths = {path for _, path in ROUTES}
    assert not paths & {"/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}
