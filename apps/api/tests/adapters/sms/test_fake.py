from collections.abc import Mapping
from typing import Any

import pytest

from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.port import SmsIndeterminate, SmsPermanent, SmsTemporary
from tests.adapters.sms.contract import BODY, KEY, TO, SmsGatewayContract

SECRET = "fake-path-secret-0123456789"


class FakeHarness:
    known_reason = "blacklisted"

    def __init__(self) -> None:
        self.secret = SECRET
        self.gateway = FakeSmsGateway(webhook_secret=SECRET)

    def arrange(self, scenario: str) -> None:
        if scenario == "send_temporary":
            self.gateway.fail_next("temporary")
        elif scenario == "send_permanent":
            self.gateway.fail_next("permanent")
        elif scenario == "send_indeterminate":
            self.gateway.fail_next("indeterminate")
        elif scenario == "healthcheck_unhealthy":
            self.gateway.healthy = False
        elif scenario == "healthcheck_ok":
            self.gateway.healthy = True

    def report_payload(self, provider_id: str, state: str, reason: str | None = None) -> Mapping[str, Any]:
        mapped = {"delivered": "delivered", "failed": "failed", "in_transit": "sent", "weird": "fnord"}[state]
        if reason is None:
            reason = self.known_reason if state == "failed" else None
        return self.gateway.deliver(provider_id, mapped, reason)

    def finish(self) -> None:
        pass


class TestFakeSmsGateway(SmsGatewayContract):
    @pytest.fixture
    def harness(self) -> FakeHarness:
        return FakeHarness()


async def test_fake_retry_with_the_same_key_and_payload_does_not_double_send():
    g = FakeSmsGateway()
    first = await g.send(TO, BODY, KEY)
    again = await g.send("0711000000", BODY, KEY)
    assert again == first and len(g.sent) == 1


async def test_fake_rejects_the_same_key_for_a_different_message():
    g = FakeSmsGateway()
    await g.send(TO, BODY, KEY)
    with pytest.raises(SmsPermanent) as e:
        await g.send(TO, BODY + " changed", KEY)
    assert e.value.code == "idempotency_key_reused" and len(g.sent) == 1


async def test_fake_counts_a_resend_after_an_indeterminate_outcome_as_a_double_send():
    g = FakeSmsGateway()
    g.fail_next("indeterminate")
    with pytest.raises(SmsIndeterminate):
        await g.send(TO, BODY, KEY)
    assert len(g.sent) == 1, "the message may have gone out"
    await g.send(TO, BODY, KEY)
    assert len(g.sent) == 2 and g.resends_after_indeterminate == 1


async def test_fake_failure_queue_is_consumed_in_order_then_sends_normally():
    g = FakeSmsGateway()
    g.fail_next("temporary", times=2, code="gateway_error")
    for _ in range(2):
        with pytest.raises(SmsTemporary) as e:
            await g.send(TO, BODY, KEY)
        assert e.value.code == "gateway_error"
    result = await g.send(TO, BODY, KEY)
    assert result.accepted and result.cost_cents == 80 and len(g.sent) == 1


async def test_fake_cost_scales_with_segments_and_tracks_delivery_states():
    g = FakeSmsGateway(unit_cost_cents=100, max_segments=5)
    result = await g.send(TO, "a" * 300, KEY)
    assert result.segments == 2 and result.cost_cents == 200
    report = g.parse_delivery_report(g.deliver(result.provider_id, "delivered"))
    assert report.state == "delivered" and g.states[result.provider_id] == "delivered"


def test_fake_takes_only_port_codes_as_failure_reasons():
    g = FakeSmsGateway()
    report = g.parse_delivery_report(g.deliver("fake-000001", "failed", "UserInBlackList"))
    assert report.failure_reason == "unknown_reason"
