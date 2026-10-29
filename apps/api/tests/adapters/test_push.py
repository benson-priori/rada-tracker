import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.push import (
    FakePushGateway,
    NullPushGateway,
    PushGateway,
    PushPermanent,
    PushResult,
    PushTemporary,
    select,
)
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

    def gateway(self) -> PushGateway:
        raise NotImplementedError

    async def test_a_valid_send_returns_a_push_result(self):
        assert isinstance(await self.gateway().send(TOKEN, TITLE, BODY, {"k": "v"}, KEY), PushResult)

    @pytest.mark.parametrize(*INVALID_SENDS)
    async def test_invalid_input_is_permanent_with_the_same_code(self, token, title, body, data, code):
        with pytest.raises(PushPermanent) as e:
            await self.gateway().send(token, title, body, data, KEY)
        assert e.value.code == code

    async def test_a_bad_idempotency_key_is_permanent(self):
        with pytest.raises(PushPermanent) as e:
            await self.gateway().send(TOKEN, TITLE, BODY, {}, "has spaces and/slashes")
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
