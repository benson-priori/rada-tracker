from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.sms import africastalking as at, select
from rada.adapters.sms.africastalking import AfricasTalkingSms
from rada.adapters.sms.decorators import MeteredSms, RetryingSms
from rada.adapters.sms.meter import MemoryCostMeter
from rada.adapters.sms.port import (
    FAILURE_REASONS,
    UNKNOWN_REASON,
    SmsIndeterminate,
    SmsPermanent,
    SmsTemporary,
    parse_cost_cents,
)
from rada.core.settings import Settings
from tests.adapters.replay import RecordingTransport, ReplayTransport
from tests.adapters.sandbox import (
    RECORD,
    RECORD_REASON,
    provider_answer,
    recorded,
    replay,
    sandbox,
    save_recording,
)
from tests.adapters.sms.contract import BODY, KEY, TO, SmsGatewayContract

CASSETTES = Path(__file__).parent / "cassettes" / "africastalking"
SECRET = "at-path-secret-0123456789abcdef"
REPORT_STATUS = {"delivered": "Success", "failed": "Failed", "in_transit": "Buffered", "weird": "Fnord"}


class ReplayHarness:
    known_reason = "UserInBlackList"

    def __init__(self) -> None:
        self.secret = SECRET
        self.transport = ReplayTransport()
        self.gateway = AfricasTalkingSms(
            username="sandbox",
            api_key="not-a-real-key",
            environment="sandbox",
            webhook_secret=SECRET,
            transport=self.transport,
        )

    def arrange(self, scenario: str) -> None:
        if scenario != "none":
            self.transport.load(CASSETTES / f"{scenario}.json")

    def report_payload(self, provider_id: str, state: str, reason: str | None = None) -> Mapping[str, Any]:
        if reason is None:
            reason = self.known_reason if state == "failed" else ""
        return {
            "id": provider_id,
            "status": REPORT_STATUS[state],
            "phoneNumber": TO,
            "networkCode": "63902",
            "failureReason": reason,
            "retryCount": "0",
        }

    def finish(self) -> None:
        assert self.transport.exhausted(), (
            f"cassette not fully consumed: {len(self.transport.queue)} interaction(s) left"
        )


class TestAfricasTalkingReplay(SmsGatewayContract):
    @pytest.fixture
    def harness(self) -> ReplayHarness:
        return ReplayHarness()


def test_cassettes_are_labelled_with_provenance():
    for path in CASSETTES.glob("*.json"):
        t = ReplayTransport()
        t.load(path)
        assert t.meta["source"] in ("handwritten-from-docs", "sandbox", "production"), path.name
        assert t.meta["recorded_at"] >= "2026-10-16", path.name


@pytest.mark.parametrize(
    "text, cents",
    [
        ("KES 0.8000", 80),
        ("KES 1.00", 100),
        ("KES 12.345", 1235),
        ("USD 0.80", None),
        ("", None),
        (None, None),
        ("free", None),
    ],
)
def test_cost_parsing_is_decimal_and_currency_checked(text, cents):
    assert parse_cost_cents(text) == cents


@pytest.mark.parametrize(
    "code, status, expected, error_code",
    [
        (100, "Processed", None, None),
        (101, "Success", None, None),
        (102, "Queued", None, None),
        (401, "RiskHold", SmsTemporary, "risk_hold"),
        (402, "InvalidSenderId", SmsPermanent, "invalid_sender_id"),
        (403, "InvalidPhoneNumber", SmsPermanent, "invalid_msisdn"),
        (404, "UnsupportedNumberType", SmsPermanent, "unsupported_number_type"),
        (405, "InsufficientBalance", SmsTemporary, "insufficient_balance"),
        (406, "UserInBlacklist", SmsPermanent, "blacklisted"),
        (407, "CouldNotRoute", SmsTemporary, "could_not_route"),
        (409, "DoNotDisturbRejection", SmsPermanent, "do_not_disturb"),
        (500, "InternalServerError", SmsTemporary, "provider_internal_error"),
        (501, "GatewayError", SmsTemporary, "gateway_error"),
        (502, "RejectedByGateway", SmsPermanent, "rejected_by_gateway"),
        (777, "Fnord", SmsIndeterminate, "unknown_provider_status"),
        ("x", "Broken", SmsIndeterminate, "unknown_provider_status"),
    ],
)
def test_every_documented_status_code_maps_to_an_outcome_class(code, status, expected, error_code):
    g = AfricasTalkingSms("sandbox", "not-a-real-key", transport=ReplayTransport())
    recipient = {"statusCode": code, "status": status, "number": TO, "cost": "KES 0.8000", "messageId": "ATXid_1"}
    if expected is None:
        r = g._result(recipient, 1)
        assert r.accepted and r.provider_id == "ATXid_1" and r.cost_cents == 80
    else:
        with pytest.raises(expected) as e:
            g._result(recipient, 1)
        assert e.value.code == error_code and e.value.detail == {"status_code": code}
        if error_code == "insufficient_balance":
            assert e.value.retry_after == 3600.0


async def test_insufficient_balance_without_recipients_is_temporary_with_a_long_retry_after():
    h = ReplayHarness()
    h.arrange("send_insufficient_balance")
    with pytest.raises(SmsTemporary) as e:
        await h.gateway.send(TO, BODY, KEY)
    assert e.value.code == "insufficient_balance" and e.value.retry_after == 3600.0
    h.finish()


async def test_http_503_from_the_provider_is_temporary_and_carries_retry_after():
    h = ReplayHarness()
    h.arrange("send_http_503")
    with pytest.raises(SmsTemporary) as e:
        await h.gateway.send(TO, BODY, KEY)
    assert e.value.code == "http_503" and e.value.retry_after == 30.0
    h.finish()


async def test_sender_id_is_sent_as_from_and_the_api_key_only_travels_in_the_header():
    t = ReplayTransport()
    t.load(CASSETTES / "send_ok_with_sender.json")
    g = AfricasTalkingSms("sandbox", "not-a-real-key", sender_id="RADA", transport=t)
    await g.send(TO, BODY, KEY)
    req = t.played[0]
    assert req.headers["apiKey"] == "not-a-real-key" and b"not-a-real-key" not in req.content
    assert b"from=RADA" in req.content
    assert t.exhausted()


def test_unknown_delivery_statuses_are_counted_not_raised():
    g = AfricasTalkingSms("sandbox", "not-a-real-key", transport=ReplayTransport())
    r = g.parse_delivery_report({"id": "ATXid_9", "status": "SomethingNew"})
    assert r.state == "unknown" and g.unknown_states == 1


@pytest.mark.parametrize("name, code", sorted(at.FAILURE_REASONS.items()))
def test_every_documented_failure_reason_maps_to_a_code_of_the_port(name, code):
    g = AfricasTalkingSms("sandbox", "not-a-real-key", transport=ReplayTransport())
    report = g.parse_delivery_report({"id": "ATXid_1", "status": "Failed", "failureReason": name})
    assert report.failure_reason == code and g.unknown_reasons == 0


def test_the_table_covers_the_whole_port_vocabulary():
    assert set(at.FAILURE_REASONS.values()) == FAILURE_REASONS - {UNKNOWN_REASON}


def test_unknown_failure_reasons_are_counted_and_never_kept_as_prose():
    g = AfricasTalkingSms("sandbox", "not-a-real-key", transport=ReplayTransport())
    r = g.parse_delivery_report({"id": "ATXid_9", "status": "Rejected", "failureReason": "New, call +254711000000"})
    assert r.state == "failed" and r.failure_reason == UNKNOWN_REASON and g.unknown_reasons == 1


def test_a_delivery_report_for_the_literal_none_id_is_rejected():
    g = AfricasTalkingSms("sandbox", "not-a-real-key", transport=ReplayTransport())
    with pytest.raises(SmsPermanent) as e:
        g.parse_delivery_report({"id": "None", "status": "Success"})
    assert e.value.code == "bad_delivery_report"


@pytest.mark.parametrize("message_id", ["None", "", None, 12345, "has space", "a" * 101, "id" + chr(0x202E)])
def test_an_accepted_send_with_an_unusable_message_id_is_sent_with_no_ref(message_id):
    g = AfricasTalkingSms("sandbox", "not-a-real-key", transport=ReplayTransport())
    recipient = {"statusCode": 101, "status": "Success", "number": TO, "cost": "KES 0.8000", "messageId": message_id}
    r = g._result(recipient, 1)
    assert r.accepted and r.provider_id == "" and r.cost_cents == 80


def test_select_refuses_africastalking_without_credentials_and_lists_valid_names():
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(sms_gateway="africastalking", _env_file=None))
    assert e.value.code == "missing_setting" and "RADA_AT_API_KEY" in str(e.value)
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(sms_gateway="twilio", _env_file=None))
    assert "africastalking, fake" in str(e.value)


def test_select_composes_meter_outside_retry_and_builds_the_real_adapter_from_settings():
    s = Settings(
        sms_gateway="africastalking",
        at_username="sandbox",
        at_api_key="not-a-real-key",
        at_environment="sandbox",
        _env_file=None,
    )
    g = select(s, meter=MemoryCostMeter(daily_budget_cents=1000), purpose="otp")
    assert (
        isinstance(g, MeteredSms) and isinstance(g.inner, RetryingSms) and isinstance(g.inner.inner, AfricasTalkingSms)
    )
    assert g.inner.inner.client.base_url.host == "api.sandbox.africastalking.com"
    assert g.name == "africastalking"
    bare = select(Settings(_env_file=None))
    assert isinstance(bare, RetryingSms) and bare.name == "fake"


def test_bad_environment_is_a_config_error():
    with pytest.raises(AdapterConfigError):
        AfricasTalkingSms("sandbox", "not-a-real-key", environment="staging")  # type: ignore[arg-type]


def test_production_host_is_fixed_and_allowlisted():
    g = AfricasTalkingSms("user", "not-a-real-key", environment="production", transport=ReplayTransport())
    assert g.client.base_url.host == "api.africastalking.com"
    assert {"api.sandbox.africastalking.com", "api.africastalking.com"} == at.ALLOW


async def _sandbox_scenario(g: AfricasTalkingSms, scenario: str) -> None:
    if scenario == "send_ok":
        result = await g.send(TO, BODY, KEY)
        assert result.accepted and result.provider_id
    else:
        assert (await g.healthcheck()).ok


@pytest.mark.skipif(not RECORD, reason=RECORD_REASON)
async def test_record_sandbox_cassettes():
    s = sandbox("RADA_AT_USERNAME", "RADA_AT_API_KEY")
    for scenario in ("send_ok", "healthcheck_ok"):
        t = RecordingTransport()
        g = AfricasTalkingSms(s["RADA_AT_USERNAME"], s["RADA_AT_API_KEY"], environment="sandbox", transport=t)
        with provider_answer(scenario):
            await _sandbox_scenario(g, scenario)
        await t.aclose()
        save_recording(t, CASSETTES / f"sandbox_{scenario}.json", [s["RADA_AT_API_KEY"]])


async def test_sandbox_recordings_replay_through_the_adapter():
    for scenario, path in recorded(CASSETTES).items():
        t = replay(path)
        await _sandbox_scenario(
            AfricasTalkingSms("sandbox", "not-a-real-key", environment="sandbox", transport=t), scenario
        )
        assert t.exhausted(), path.name
