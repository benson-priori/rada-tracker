"""Error envelope and security headers. Enforces REVIEW R1.5, R2.2, R8.3 and threat-model deltas 11, 12."""

import logging

import asyncpg
import pytest
from fastapi import APIRouter

from rada.core.errors import DbUnavailable, RadaError, error_from_pg
from tests.security.conftest import bearer, otp_login


async def test_404_401_403_bodies_share_one_shape(client, world):
    tokens = await otp_login(client, world)
    anon = await client.get("/nope")
    authed = await client.get("/nope", headers=bearer(tokens))
    forbidden = await client.get("/office/devices", headers=bearer(tokens))
    missing = await client.get("/me")
    for r in (anon, authed, forbidden, missing):
        body = r.json()
        assert set(body) == {"error"} and set(body["error"]) == {"code", "status", "request_id"}
        assert body["error"]["status"] == r.status_code
        assert r.headers["x-request-id"] == body["error"]["request_id"]
    assert anon.status_code == 404 and forbidden.status_code == 403 and missing.status_code == 401


async def test_validation_error_does_not_echo_input(client, world):
    r = await client.post("/auth/otp/send", json={"email": "not-an-XSS-email", "x": "SECRET-VALUE"})
    assert r.status_code == 400
    assert "XSS" not in r.text and "SECRET-VALUE" not in r.text and "input" not in r.json()["error"]
    assert sorted(r.json()["error"]["fields"], key=lambda f: f["path"]) == [
        {"path": "body.email", "type": "value_error"},
        {"path": "body.x", "type": "extra_forbidden"},
    ]


async def test_malformed_json_and_wrong_content_type_are_400(client, world):
    r = await client.post("/auth/otp/send", content=b'{"phone": ', headers={"content-type": "application/json"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid"
    r = await client.post(
        "/auth/otp/send", content=b"phone=1", headers={"content-type": "application/x-www-form-urlencoded"}
    )
    assert r.status_code == 400


async def test_unhandled_exception_is_generic_500(world, client):
    router = APIRouter()

    @router.get("/boom")
    async def boom():
        raise RuntimeError("database password is hunter2")

    @router.get("/boom-rada")
    async def boom_rada():
        raise RadaError("schema detail leaked")

    world.app.include_router(router)
    for path in ("/boom", "/boom-rada"):
        r = await client.get(path)
        assert r.status_code == 500
        assert r.json()["error"]["code"] == "internal" and "hunter2" not in r.text and "schema" not in r.text


async def test_security_headers_on_every_response(client, world):
    for r in (await client.get("/nope"), await client.post("/auth/otp/send", json={"phone": "+254712345678"})):
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert "server" not in r.headers
        assert len(r.headers["x-request-id"]) == 32


async def test_body_cap(client, world):
    big = {"phone": "+254712345678", "pad": "x" * (world.settings.api_body_max_bytes + 10)}
    r = await client.post("/auth/otp/send", json=big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"
    r = await client.post(
        "/auth/otp/send", content=b"x" * 10, headers={"content-length": "999999999", "content-type": "application/json"}
    )
    assert r.status_code == 413


async def test_method_not_allowed_is_enveloped(client, world):
    r = await client.put("/auth/otp/send", json={"phone": "+254712345678"})
    assert r.status_code == 405 and r.json()["error"]["code"] == "method_not_allowed"


async def test_rate_limited_has_retry_after_and_nothing_else(client, world):
    for _ in range(3):
        await client.post("/auth/otp/send", json={"email": "owner@rada.example"})
    r = await client.post("/auth/otp/send", json={"email": "owner@rada.example"})
    assert r.status_code == 429
    assert set(r.json()["error"]) == {"code", "status", "request_id"}
    assert r.headers["retry-after"].isdigit()


async def test_server_side_codes_never_reach_the_client(world, client):
    """A 5xx code names one of our internals, so the envelope must not carry it. A 503 keeps its status for the
    retry signal but not its code. Enforces REVIEW R8.3 and answers the app session's question of 2026-10-17."""
    from fastapi import APIRouter

    from rada.core.errors import DbUnavailable, GrantMissing
    from rada.identity.errors import Unavailable

    router = APIRouter()

    @router.get("/grant")
    async def grant():
        raise GrantMissing("permission denied for function identity.otp_issue")

    @router.get("/db")
    async def db():
        raise DbUnavailable("ConnectionDoesNotExistError")

    @router.get("/breach")
    async def breach():
        raise Unavailable(code="breach_check_unavailable")

    @router.get("/email")
    async def email():
        raise Unavailable(code="email_unavailable")

    world.app.include_router(router)

    r = await client.get("/grant")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal"
    assert "grant" not in r.text and "identity.otp_issue" not in r.text

    for path in ("/db", "/breach"):
        r = await client.get(path)
        assert r.status_code == 503, path
        assert r.json()["error"]["code"] == "unavailable", path
        assert r.headers["retry-after"] == "30"
        assert "db_unavailable" not in r.text and "breach" not in r.text

    r = await client.get("/email")
    assert r.status_code == 503 and r.json()["error"]["code"] == "email_unavailable"


async def test_a_transaction_conflict_asks_for_a_one_second_retry_and_hides_its_sqlstate(world, client):
    """`DbBusy` (deadlock 40P01, serialization 40001, lock timeout 55P03) was rolled back, so retrying soon is
    safe and usually succeeds; a database that is down keeps 30 s. Neither code nor SQLSTATE reaches the client."""
    from rada.core.errors import DbBusy

    router = APIRouter()

    @router.post("/busy")
    async def busy():
        raise DbBusy("deadlock detected", detail={"sqlstate": "40P01"})

    world.app.include_router(router)
    r = await client.post("/busy")
    assert r.status_code == 503 and r.headers["retry-after"] == "1"
    assert r.json()["error"]["code"] == "unavailable"
    assert "db_busy" not in r.text and "40P01" not in r.text and "deadlock" not in r.text


@pytest.mark.parametrize(
    ("cause", "build", "fields"),
    [
        (
            TimeoutError("password=hunter2 host=10.0.0.5"),
            lambda e: DbUnavailable(type(e).__name__, detail={"stage": "acquire"}),
            "cause=TimeoutError sqlstate=- stage=acquire",
        ),
        (
            asyncpg.exceptions.QueryCanceledError("canceling statement due to statement timeout, password=hunter2"),
            error_from_pg,
            "cause=QueryCanceledError sqlstate=57014 stage=-",
        ),
        (None, lambda _: DbUnavailable("no cause"), "cause=- sqlstate=- stage=-"),
    ],
)
async def test_a_503_is_logged_with_where_and_why_and_nothing_from_the_request_or_the_failure(
    world, client, caplog, cause, build, fields
):
    """The log line is the only place the precise failure lives, so it names the verb, the route's template and the
    cause, and leaves out the path as requested (a callback's path is a secret), the message and the host."""
    router = APIRouter()

    @router.get("/live/{secret}")
    async def fail(secret: str):
        if cause is None:
            raise build(None)
        try:
            raise cause
        except Exception as e:
            raise build(e) from e

    world.app.include_router(router)
    with caplog.at_level(logging.ERROR, logger="rada.api.security"):
        r = await client.get("/live/s3cr3t-value")
    assert r.status_code == 503
    [line] = [rec.getMessage() for rec in caplog.records if rec.name == "rada.api.security"]
    request_id = r.json()["error"]["request_id"]
    assert line == f"request_id={request_id} code=db_unavailable status=503 method=GET route=/live/{{secret}} {fields}"
    assert "s3cr3t-value" not in line and "hunter2" not in line and "10.0.0.5" not in line
