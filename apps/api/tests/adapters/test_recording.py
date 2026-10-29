"""The cassette recorder keeps credentials out of the repository, offline: the provider is an httpx mock."""

import base64
import gzip
import json

import httpx
import pytest

from rada.adapters.payments.port import PaymentPermanent
from tests.adapters import sandbox as sb
from tests.adapters.replay import SCRUBBED, RecordingTransport, ReplayTransport

TOKEN = "live-looking-access-token-0123456789"
CREDENTIAL = "encrypted-initiator-credential-0123456789"
BODY = {"ShortCode": "600123", "SecurityCredential": CREDENTIAL, "CommandID": "TransactionStatusQuery"}


def provider(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/oauth":
        return httpx.Response(200, json={"access_token": TOKEN, "expires_in": "3599"})
    return httpx.Response(200, json={"ResponseCode": "0"})


async def record() -> RecordingTransport:
    t = RecordingTransport(scrub_fields=("ShortCode", "SecurityCredential"))
    t.inner = httpx.MockTransport(provider)
    async with httpx.AsyncClient(base_url="https://sandbox.example.test", transport=t) as c:
        await c.get("/oauth", auth=("consumer-key", "consumer-secret"))
        await c.post("/query", json=BODY, headers={"Authorization": f"Bearer {TOKEN}"})
    return t


async def test_scrubbed_request_fields_tokens_and_auth_headers_never_reach_the_cassette():
    text = (await record()).dumps()
    basic = base64.b64encode(b"consumer-key:consumer-secret").decode()
    for secret in (TOKEN, CREDENTIAL, "600123", "consumer-secret", basic):
        assert secret not in text
    interactions = json.loads(text)["interactions"]
    assert interactions[0]["response"]["json"] == {"access_token": SCRUBBED, "expires_in": "3599"}
    assert interactions[1]["request"]["json"]["CommandID"] == "TransactionStatusQuery"
    assert interactions[1]["request"]["headers_present"] == ["authorization"]


async def replay_query(path, body: dict) -> None:
    t = ReplayTransport()
    t.load(path)
    async with httpx.AsyncClient(base_url="https://sandbox.example.test", transport=t) as c:
        await c.get("/oauth", auth=("k", "s"))
        await c.post("/query", json=body, headers={"Authorization": "Bearer b"})


async def test_a_scrubbed_field_replays_against_any_non_empty_value_and_nothing_else(tmp_path):
    path = tmp_path / "c.json"
    (await record()).dump(path)
    await replay_query(path, BODY | {"ShortCode": "600986", "SecurityCredential": "x"})
    with pytest.raises(AssertionError, match="json field 'ShortCode' is empty"):
        await replay_query(path, BODY | {"ShortCode": ""})
    with pytest.raises(AssertionError, match="json field 'CommandID'"):
        await replay_query(path, BODY | {"CommandID": "Other"})
    with pytest.raises(AssertionError, match="json fields"):
        await replay_query(path, {"ShortCode": "1"})


async def test_a_compressed_provider_response_reaches_the_adapter_decoded_once():
    def gzipping(request: httpx.Request) -> httpx.Response:
        body = gzip.compress(json.dumps({"ResponseCode": "0"}).encode())
        return httpx.Response(
            200, content=body, headers={"content-encoding": "gzip", "content-type": "application/json"}
        )

    t = RecordingTransport()
    t.inner = httpx.MockTransport(gzipping)
    async with httpx.AsyncClient(base_url="https://sandbox.example.test", transport=t) as c:
        response = await c.get("/oauth")
    assert response.json() == {"ResponseCode": "0"}
    assert t.interactions[0]["response"]["json"] == {"ResponseCode": "0"}


async def test_a_recording_that_still_holds_a_credential_is_never_written(tmp_path):
    t = RecordingTransport(scrub_fields=())
    t.inner = httpx.MockTransport(provider)
    async with httpx.AsyncClient(base_url="https://sandbox.example.test", transport=t) as c:
        await c.post("/query", json=BODY)
    path = tmp_path / "sandbox_status_ok.json"
    with pytest.raises(pytest.fail.Exception) as e:
        sb.save_recording(t, path, [CREDENTIAL])
    assert not path.exists() and CREDENTIAL not in str(e.value)


def test_the_form_is_read_after_the_environment_and_blank_fields_skip(tmp_path, monkeypatch):
    form = tmp_path / "sandbox.env"
    form.write_bytes(b"RADA_AT_USERNAME=sandbox\nRADA_AT_API_KEY=\n")
    monkeypatch.setattr(sb, "SANDBOX_ENV", form)
    monkeypatch.delenv("RADA_AT_API_KEY", raising=False)
    with pytest.raises(pytest.skip.Exception, match="RADA_AT_API_KEY"):
        sb.sandbox("RADA_AT_USERNAME", "RADA_AT_API_KEY")
    monkeypatch.setenv("RADA_AT_API_KEY", " from-env ")
    assert sb.sandbox("RADA_AT_USERNAME", "RADA_AT_API_KEY") == {
        "RADA_AT_USERNAME": "sandbox",
        "RADA_AT_API_KEY": "from-env",
    }


def test_a_provider_refusal_is_reported_by_its_code_and_detail_only():
    with pytest.raises(pytest.fail.Exception) as e, sb.provider_answer("register_ok"):
        raise PaymentPermanent("register_rejected", "provider prose", detail={"response_code": "1"})
    assert str(e.value) == "register_ok: PaymentPermanent(register_rejected) {'response_code': '1'}"


def test_the_form_lives_where_git_ignores_it():
    root = sb.SANDBOX_ENV.parents[1]
    assert sb.SANDBOX_ENV.parent.name == ".local"
    assert ".local/" in (root / ".gitignore").read_text(encoding="utf-8").splitlines()
