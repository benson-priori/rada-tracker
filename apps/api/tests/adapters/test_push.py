import json
import secrets

import httpx
import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.push import (
    ExpoPush,
    FakePushGateway,
    NullPushGateway,
    PushGateway,
    PushIndeterminate,
    PushPermanent,
    PushReceipt,
    PushResult,
    PushTemporary,
    select,
)
from rada.adapters.push.expo import RECEIPTS_PATH, SEND_PATH
from rada.core.settings import Settings

TOKEN = "fcm-token-" + "a" * 60
KEY = "push:00000000-0000-0000-0000-000000000001"
TITLE = "Trip closed"
BODY = "KDA 123X closed a trip at 14:05 with no M-Pesa payment."


async def test_fake_records_sends_and_is_idempotent_per_key():
    g = FakePushGateway()
    first = await g.send(TOKEN, TITLE, BODY, {"trip_id": "12"}, KEY)
    again = await g.send(TOKEN, TITLE, BODY, {"trip_id": "12"}, KEY)
    assert first == again and first.accepted and first.provider_id
    assert len(g.sent) == 1
    with pytest.raises(PushPermanent) as e:
        await g.send(TOKEN, TITLE, "a different body", {}, KEY)
    assert e.value.code == "idempotency_key_reused" and len(g.sent) == 1


INVALID_SENDS = (
    "token, title, body, data, code",
    [
        ("", TITLE, BODY, {}, "invalid_device_token"),
        ("has space", TITLE, BODY, {}, "invalid_device_token"),
        (TOKEN, "", BODY, {}, "empty_title"),
        (TOKEN, "t" * 101, BODY, {}, "title_too_long"),
        (TOKEN, TITLE, "b\x00", {}, "control_characters"),
        (TOKEN, TITLE, "b" * 1001, {}, "body_too_long"),
        (TOKEN, TITLE, BODY, {str(i): "x" for i in range(21)}, "too_much_data"),
        (TOKEN, TITLE, BODY, {"k": "v" * 1001}, "invalid_data"),
    ],
)


@pytest.mark.parametrize(*INVALID_SENDS)
async def test_validation_rejects_bad_input_before_the_provider(token, title, body, data, code):
    g = FakePushGateway()
    with pytest.raises(PushPermanent) as e:
        await g.send(token, title, body, data, KEY)
    assert e.value.code == code and g.sent == []


async def test_bad_idempotency_key_is_rejected():
    g = FakePushGateway()
    with pytest.raises(PushPermanent) as e:
        await g.send(TOKEN, TITLE, BODY, {}, "has spaces and/slashes")
    assert e.value.code == "invalid_idempotency_key"


async def test_fake_failure_queue_and_health():
    g = FakePushGateway()
    g.fail_next("temporary")
    with pytest.raises(PushTemporary):
        await g.send(TOKEN, TITLE, BODY, {}, KEY)
    assert (await g.send(TOKEN, TITLE, BODY, {}, KEY)).accepted
    assert (await g.healthcheck()).ok
    g.healthy = False
    assert (await g.healthcheck()).ok is False


async def test_null_gateway_validates_then_drops_and_stays_healthy():
    g = NullPushGateway()
    result = await g.send(TOKEN, TITLE, BODY, {"k": "v"}, KEY)
    assert result == PushResult("", False) and g.suppressed == 1
    with pytest.raises(PushPermanent):
        await g.send("", TITLE, BODY, {}, KEY)
    assert g.suppressed == 1
    assert (await g.healthcheck()).ok


def test_select_defaults_to_none_and_fcm_is_not_yet_a_valid_name():
    assert isinstance(select(Settings(_env_file=None)), NullPushGateway)
    assert isinstance(select(Settings(push_gateway="fake", _env_file=None)), FakePushGateway)
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(push_gateway="fcm", _env_file=None))
    assert "fake, none" in str(e.value)


class PushGatewayContract:
    """Every PushGateway passes this unchanged, including `none`, which validates before it drops."""

    token = TOKEN

    def gateway(self) -> PushGateway:
        raise NotImplementedError

    async def test_a_valid_send_returns_a_push_result(self):
        assert isinstance(await self.gateway().send(self.token, TITLE, BODY, {"k": "v"}, KEY), PushResult)

    @pytest.mark.parametrize(*INVALID_SENDS)
    async def test_invalid_input_is_permanent_with_the_same_code(self, token, title, body, data, code):
        with pytest.raises(PushPermanent) as e:
            await self.gateway().send(token, title, body, data, KEY)
        assert e.value.code == code

    async def test_a_bad_idempotency_key_is_permanent(self):
        with pytest.raises(PushPermanent) as e:
            await self.gateway().send(self.token, TITLE, BODY, {}, "has spaces and/slashes")
        assert e.value.code == "invalid_idempotency_key"

    async def test_healthcheck_is_truthful(self):
        g = self.gateway()
        health = await g.healthcheck()
        assert health.ok and health.adapter == g.name


class TestNullPushContract(PushGatewayContract):
    def gateway(self) -> PushGateway:
        return NullPushGateway()


class TestFakePushContract(PushGatewayContract):
    def gateway(self) -> PushGateway:
        return FakePushGateway()


async def test_fake_holds_receipts_and_fails_with_a_chosen_code():
    g = FakePushGateway()
    g.fail_next("permanent", code="device_not_registered")
    with pytest.raises(PushPermanent) as e:
        await g.send(TOKEN, TITLE, BODY, {}, KEY)
    assert e.value.code == "device_not_registered"
    sent = await g.send(TOKEN, TITLE, BODY, {}, KEY)
    held = PushReceipt(sent.provider_id, "failed", "device_not_registered")
    g.hold_receipt(held)
    assert await g.receipts([sent.provider_id, "fake-push-999999"]) == [held]
    assert g.receipt_asks == [[sent.provider_id, "fake-push-999999"]]


EXPO_TOKEN = "ExponentPushToken[" + "x" * 22 + "]"
TICKET = "0a1b2c3d-0000-4000-8000-000000000001"


def _answer(*, ticket=None, receipts=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == SEND_PATH:
            return httpx.Response(200, json={"data": [ticket or {"status": "ok", "id": TICKET}]})
        return httpx.Response(200, json={"data": receipts or {}})

    return handler


def _expo(handler, access_token=None) -> ExpoPush:
    return ExpoPush(access_token=access_token, transport=httpx.MockTransport(handler))


class TestExpoPushContract(PushGatewayContract):
    token = EXPO_TOKEN

    def gateway(self) -> PushGateway:
        return _expo(_answer())


async def test_expo_sends_one_message_and_returns_its_ticket():
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return _answer()(request)

    assert await _expo(handler).send(EXPO_TOKEN, TITLE, BODY, {"trip_id": "12"}, KEY) == PushResult(TICKET, True)
    (request,) = seen
    assert (request.method, request.url.host, request.url.path) == ("POST", "exp.host", SEND_PATH)
    assert "authorization" not in request.headers
    message = {"to": EXPO_TOKEN, "title": TITLE, "body": BODY, "sound": "default", "priority": "high"}
    assert json.loads(request.content) == [{**message, "data": {"trip_id": "12"}}]
    odd = _expo(_answer(ticket={"status": "ok", "id": "has space"}))
    assert await odd.send(EXPO_TOKEN, TITLE, BODY, {}, KEY) == PushResult("", True)


async def test_expo_sends_the_access_token_only_when_one_is_set():
    access = secrets.token_urlsafe(24)
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return _answer()(request)

    await _expo(handler, access).send(EXPO_TOKEN, TITLE, BODY, {}, KEY)
    assert seen == [f"Bearer {access}"]
    chosen = select(Settings(push_gateway="expo", expo_access_token=access, _env_file=None))
    assert isinstance(chosen, ExpoPush) and chosen.client.headers["authorization"] == f"Bearer {access}"
    bare = select(Settings(push_gateway="expo", _env_file=None))
    assert isinstance(bare, ExpoPush) and "authorization" not in bare.client.headers


async def test_expo_refuses_before_the_network_what_expo_would_refuse():
    calls = []

    def handler(request):
        calls.append(request)
        return _answer()(request)

    g = _expo(handler)
    for token in (TOKEN, "ExponentPushToken[]", "ExpoPushToken[" + "a" * 65 + "]", EXPO_TOKEN + "x"):
        with pytest.raises(PushPermanent) as e:
            await g.send(token, TITLE, BODY, {}, KEY)
        assert e.value.code == "invalid_device_token"
    with pytest.raises(PushPermanent) as e:
        await g.send(EXPO_TOKEN, TITLE, BODY, {str(i): "x" * 1000 for i in range(5)}, KEY)
    assert e.value.code == "message_too_big"
    assert calls == []


@pytest.mark.parametrize(
    "error, family, code",
    [
        ("DeviceNotRegistered", PushPermanent, "device_not_registered"),
        ("MessageTooBig", PushPermanent, "message_too_big"),
        ("MessageRateExceeded", PushTemporary, "rate_limited"),
        ("MismatchSenderId", PushPermanent, "mismatch_sender_id"),
        ("InvalidCredentials", PushPermanent, "invalid_credentials"),
        ("SomethingExpoAddsLater", PushPermanent, "unknown_reason"),
        (None, PushPermanent, "unknown_reason"),
    ],
)
async def test_expo_ticket_errors_map_onto_the_port_and_never_echo_the_token(error, family, code):
    ticket = {"status": "error", "message": f'"{EXPO_TOKEN}" is not a registered push notification recipient'}
    if error:
        ticket["details"] = {"error": error}
    with pytest.raises(family) as e:
        await _expo(_answer(ticket=ticket)).send(EXPO_TOKEN, TITLE, BODY, {}, KEY)
    assert e.value.code == code
    assert EXPO_TOKEN not in str(e.value) and EXPO_TOKEN not in json.dumps(e.value.detail)


@pytest.mark.parametrize(
    "status, family, code",
    [
        (401, PushPermanent, "invalid_credentials"),
        (403, PushPermanent, "invalid_credentials"),
        (400, PushPermanent, "http_400"),
        (429, PushTemporary, "http_429"),
        (502, PushIndeterminate, "http_502"),
    ],
)
async def test_expo_http_answers_map_onto_the_port(status, family, code):
    def handler(request):
        return httpx.Response(status, json={"errors": [{"code": "X", "message": "m"}]}, headers={"retry-after": "30"})

    with pytest.raises(family) as e:
        await _expo(handler).send(EXPO_TOKEN, TITLE, BODY, {}, KEY)
    assert e.value.code == code
    if status == 429:
        assert e.value.retry_after == 30


async def test_expo_never_takes_a_lost_or_strange_answer_as_sent():
    def lost(request):
        raise httpx.ReadTimeout("lost", request=request)

    with pytest.raises(PushIndeterminate) as e:
        await _expo(lost).send(EXPO_TOKEN, TITLE, BODY, {}, KEY)
    assert e.value.code == "response_lost"
    for answer, code in (
        ({"data": []}, "unknown_provider_answer"),
        ({"data": [{"status": "ok"}, {"status": "ok"}]}, "unknown_provider_answer"),
        ({"data": [{"status": "queued"}]}, "unknown_provider_status"),
    ):
        with pytest.raises(PushIndeterminate) as e:
            await _expo(lambda request, a=answer: httpx.Response(200, json=a)).send(EXPO_TOKEN, TITLE, BODY, {}, KEY)
        assert e.value.code == code
    rejected = _expo(lambda request: httpx.Response(200, json={"errors": [{"code": "PUSH_TOO_MANY_EXPERIENCE_IDS"}]}))
    with pytest.raises(PushPermanent) as e:
        await rejected.send(EXPO_TOKEN, TITLE, BODY, {}, KEY)
    assert e.value.code == "request_rejected"


async def test_expo_receipts_read_only_the_asked_tickets():
    t2, t3, t4, stray = (f"0a1b2c3d-0000-4000-8000-00000000000{i}" for i in range(2, 6))
    receipts = {
        TICKET: {"status": "ok"},
        t2: {"status": "error", "message": f"{EXPO_TOKEN} is gone", "details": {"error": "DeviceNotRegistered"}},
        t3: {"status": "error", "details": {"error": "SomethingExpoAddsLater"}},
        t4: {"status": "pending"},
        stray: {"status": "ok"},
    }
    asked = []

    def handler(request):
        asked.append((request.url.path, json.loads(request.content)))
        return _answer(receipts=receipts)(request)

    g = _expo(handler)
    got = await g.receipts([TICKET, t2, t3, t4, TICKET, "not-ready-yet"])
    assert asked == [(RECEIPTS_PATH, {"ids": [TICKET, t2, t3, t4, "not-ready-yet"]})]
    assert got == [
        PushReceipt(TICKET, "delivered"),
        PushReceipt(t2, "failed", "device_not_registered"),
        PushReceipt(t3, "failed", "unknown_reason"),
        PushReceipt(t4, "unknown"),
    ]
    assert (g.unknown_reasons, g.unknown_states) == (1, 1)
    with pytest.raises(PushTemporary) as e:
        await _expo(lambda request: httpx.Response(200, json={"errors": []})).receipts([TICKET])
    assert e.value.code == "unknown_provider_answer"


@pytest.mark.parametrize("tickets", [[], [f"t{i}" for i in range(1001)], ["has space"], [""], TICKET])
async def test_expo_receipts_ask_for_1_to_1000_well_formed_tickets(tickets):
    with pytest.raises(PushPermanent) as e:
        await _expo(_answer()).receipts(tickets)
    assert e.value.code == "invalid_tickets"


async def test_expo_health_is_false_when_expo_refuses_the_credentials():
    health = await _expo(lambda request: httpx.Response(401, json={})).healthcheck()
    assert not health.ok and health.adapter == "expo" and health.detail.startswith("invalid_credentials")
