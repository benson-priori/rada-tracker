"""Webhook origin guard. Enforces REVIEW R6.3, R7.2 and threat-model delta 16."""

import inspect
import logging
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, Depends, Request

from rada.api.security import webhooks as wh
from rada.api.security.deps import rate_limited
from rada.api.security.webhooks import webhook_guard
from rada.identity import tokens
from tests.security.conftest import make_settings


def mount(world, allowed_ips, secrets):
    seen = []

    async def secret_for(shortcode):
        return secrets.get(shortcode)

    def verify_origin(meta):
        seen.append(meta)
        return meta.client_ip in allowed_ips

    router = APIRouter()
    guard = webhook_guard("daraja", secret_for, verify_origin, key_param="shortcode")

    @router.post("/mpesa/c2b/{shortcode}/{secret}", dependencies=[Depends(rate_limited("webhook")), Depends(guard)])
    async def c2b(shortcode: str, request: Request):
        return {"ResultCode": 0}

    world.app.include_router(router)
    return seen


async def test_correct_secret_and_origin_pass(client, world):
    seen = mount(world, {"196.201.214.200"}, {"600100": "s3cr3t-path-segment"})
    r = await client.post(
        "/mpesa/c2b/600100/s3cr3t-path-segment", json={"TransID": "X"}, headers={"X-Real-IP": "196.201.214.200"}
    )
    assert r.status_code == 200 and r.json() == {"ResultCode": 0}
    assert seen[-1].path_secret == "s3cr3t-path-segment" and seen[-1].client_ip == "196.201.214.200"


async def test_wrong_secret_is_404_and_logged_without_body(client, world, caplog):
    seen = mount(world, {"196.201.214.200"}, {"600100": "s3cr3t-path-segment"})
    with caplog.at_level(logging.WARNING, logger="rada.api.security.webhooks"):
        r = await client.post(
            "/mpesa/c2b/600100/wrong", json={"TransID": "LEAK-ME"}, headers={"X-Real-IP": "196.201.214.200"}
        )
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert seen == []
    assert "webhook_reject" in caplog.text and "reason=secret" in caplog.text and "LEAK-ME" not in caplog.text
    r = await client.post("/mpesa/c2b/999999/s3cr3t-path-segment", json={}, headers={"X-Real-IP": "196.201.214.200"})
    assert r.status_code == 404


async def test_a_leaked_secret_from_a_wrong_origin_is_indistinguishable_from_a_wrong_secret(client, world, caplog):
    """A right secret from a wrong origin must not answer differently from a wrong secret, or the response
    confirms to the holder of a leaked secret that it is the right one. Enforces the app session's review
    finding of 2026-10-16 (Medium 1)."""
    mount(world, {"196.201.214.200"}, {"600100": "s3cr3t-path-segment"})
    with caplog.at_level(logging.WARNING, logger="rada.api.security.webhooks"):
        leaked = await client.post(
            "/mpesa/c2b/600100/s3cr3t-path-segment", json={"TransID": "X"}, headers={"X-Real-IP": "10.0.0.1"}
        )
        wrong = await client.post(
            "/mpesa/c2b/600100/not-the-secret", json={"TransID": "X"}, headers={"X-Real-IP": "10.0.0.1"}
        )
    assert leaked.status_code == wrong.status_code == 404
    assert leaked.json()["error"]["code"] == wrong.json()["error"]["code"] == "not_found"
    assert set(leaked.json()["error"]) == set(wrong.json()["error"])
    assert "reason=origin" in caplog.text and "reason=secret" in caplog.text
    esc = world.app.state.security.limiter.escalator
    assert len(esc.signals["ip:10.0.0.1"].failures) >= 2


async def test_secret_comparison_is_constant_time(monkeypatch):
    calls = []
    monkeypatch.setattr(wh, "equal", lambda a, b: calls.append((a, b)) or a == b)

    class Limiter:
        async def observe(self, *a):
            pass

    monkeypatch.setattr(wh, "runtime", lambda request: SimpleNamespace(settings=make_settings(), limiter=Limiter()))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/w/1/abc",
        "headers": [],
        "client": ("9.9.9.9", 1),
        "query_string": b"",
        "path_params": {"secret": "abc", "shortcode": "1"},
        "app": None,
    }
    request = Request(scope)
    guard = webhook_guard("t", lambda k: "abc", lambda m: True, key_param="shortcode")
    await guard(request)
    assert calls == [("abc", "abc")]
    assert "compare_digest" in inspect.getsource(tokens.equal)


async def test_missing_or_empty_secret_never_matches(monkeypatch):
    class Limiter:
        async def observe(self, *a):
            pass

    monkeypatch.setattr(wh, "runtime", lambda request: SimpleNamespace(settings=make_settings(), limiter=Limiter()))
    from rada.core.errors import NotFound

    guard = webhook_guard("t", lambda k: None, lambda m: True)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/w",
        "headers": [],
        "client": ("9.9.9.9", 1),
        "query_string": b"",
        "path_params": {"secret": ""},
        "app": None,
    }
    with pytest.raises(NotFound):
        await guard(Request(scope))
    guard2 = webhook_guard("t", lambda k: "", lambda m: True)
    with pytest.raises(NotFound):
        await guard2(Request(dict(scope, path_params={"secret": ""})))


async def test_the_adapter_never_sees_caller_credentials(client, world):
    """RequestMeta.headers reaches a provider adapter and may reach its logs, so the caller's credentials must
    not be in it. Enforces the app session's review finding of 2026-10-16 (Low 2)."""
    seen = mount(world, {"196.201.214.200"}, {"600100": "s3cr3t-path-segment"})
    r = await client.post(
        "/mpesa/c2b/600100/s3cr3t-path-segment",
        json={"TransID": "X"},
        headers={
            "X-Real-IP": "196.201.214.200",
            "Authorization": "Bearer rada_at_" + "a" * 43,
            "Cookie": "session=abc",
            "X-Device-Secret": "rada_ds_" + "b" * 43,
            "X-Rada-Tenant": "not-a-secret",
        },
    )
    assert r.status_code == 200
    passed = {k.lower() for k in seen[-1].headers}
    assert not passed & {"authorization", "cookie", "x-device-secret"}
    assert "x-rada-tenant" in passed, "ordinary headers still reach the adapter"
    assert "rada_at_" not in str(seen[-1].headers) and "rada_ds_" not in str(seen[-1].headers)
