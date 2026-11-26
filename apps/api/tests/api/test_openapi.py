"""The checked-in OpenAPI document the frontend generates its types from: it matches a fresh build, it names only
routes we know, and the error it describes is the one the API sends."""

from rada.api.openapi import DOCUMENT, REGENERATE, ErrorEnvelope, document, offline_app, render
from rada.api.routers import (
    alerts,
    devices,
    fleet,
    install,
    live,
    ownership,
    payments,
    reports,
    routes,
    sms_wordings,
    staff as staff_routes,
    team,
    trips,
    zones,
)
from rada.api.security.routers import account, audit, auth, sessions
from tests.api.world import BOOTSTRAP, staff

ROUTERS = (
    alerts.router,
    reports.router,
    staff_routes.router,
    sms_wordings.router,
    team.router,
    ownership.router,
    auth.router,
    sessions.router,
    account.router,
    audit.router,
    fleet.router,
    zones.router,
    devices.router,
    live.router,
    trips.router,
    routes.router,
    payments.router,
    install.router,
)


def test_the_checked_in_document_matches_a_fresh_build():
    fresh = render(document(offline_app()))
    assert DOCUMENT.exists(), f"{DOCUMENT} is missing: run `{REGENERATE}` from apps/api"
    assert DOCUMENT.read_bytes() == fresh.encode(), f"{DOCUMENT.name} is stale: run `{REGENERATE}` from apps/api"


def test_the_build_is_the_same_each_time_and_has_lf_line_ends():
    first = render(document(offline_app()))
    assert first == render(document(offline_app()))
    assert "\r" not in first and first.endswith("}\n")


def test_every_operation_comes_from_a_router_we_know():
    known = {tag for router in ROUTERS for tag in router.tags}
    for path, item in document(offline_app())["paths"].items():
        for method, operation in item.items():
            assert operation.get("tags") and set(operation["tags"]) <= known, (method, path, operation.get("tags"))


def test_no_operation_advertises_the_422_the_api_never_sends():
    doc = document(offline_app())
    for path, item in doc["paths"].items():
        for method, operation in item.items():
            assert "422" not in operation["responses"], (method, path)
            assert operation["responses"]["default"]["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/ErrorEnvelope"
            }
    assert "HTTPValidationError" not in render(doc)


async def test_a_refused_input_is_answered_with_the_documented_envelope(world):
    world.act_as(staff(BOOTSTRAP, "super"))
    r = await world.client.get("/staff/users", params={"limit": 0})
    assert r.status_code == 400
    body = ErrorEnvelope.model_validate(r.json())
    assert body.error.code == "invalid" and body.error.status == 400 and body.error.fields
    operation = document(world.app)["paths"]["/staff/users"]["get"]
    assert "400" in operation["responses"]
