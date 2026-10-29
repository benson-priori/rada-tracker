import dataclasses
import re
from collections.abc import Mapping
from typing import Any, Protocol

import pytest

from rada.adapters.errors import Indeterminate, Permanent, RequestMeta, Temporary
from rada.adapters.sms.port import (
    FAILURE_REASONS,
    UNKNOWN_REASON,
    DeliveryReport,
    SmsError,
    SmsGateway,
    SmsIndeterminate,
    SmsPermanent,
    SmsResult,
    SmsTemporary,
    provider_id_ok,
)

TO = "+254711000000"
BODY = "Rada: KDA 123X closed a trip at 14:05 with no M-Pesa payment."
KEY = "notif:00000000-0000-0000-0000-000000000001"


class SmsHarness(Protocol):
    gateway: SmsGateway
    secret: str
    known_reason: str

    def arrange(self, scenario: str) -> None: ...

    def report_payload(self, provider_id: str, state: str, reason: str | None = None) -> Mapping[str, Any]: ...

    def finish(self) -> None: ...


class SmsGatewayContract:
    @pytest.fixture(autouse=True)
    def _finish(self, harness: SmsHarness):
        yield
        harness.finish()

    async def test_send_ok_returns_a_normalised_result(self, harness: SmsHarness):
        harness.arrange("send_ok")
        result = await harness.gateway.send(TO, BODY, KEY)
        assert isinstance(result, SmsResult)
        assert result.accepted is True
        assert provider_id_ok(result.provider_id)
        assert result.segments == 1
        assert result.cost_cents is None or result.cost_cents > 0

    @pytest.mark.parametrize("to", ["+14155550100", "+2547123", "0722 12345", "+254200000000", "", "254-7-garbage"])
    async def test_non_kenyan_or_malformed_numbers_are_rejected_without_calling_the_provider(
        self, harness: SmsHarness, to
    ):
        harness.arrange("none")
        with pytest.raises(SmsPermanent) as e:
            await harness.gateway.send(to, BODY, KEY + ":n")
        assert e.value.code == "invalid_msisdn"

    async def test_local_number_formats_are_normalised_to_e164(self, harness: SmsHarness):
        harness.arrange("send_ok")
        result = await harness.gateway.send("0711 000 000", BODY, KEY)
        assert result.accepted

    @pytest.mark.parametrize(
        "body, code",
        [
            ("", "empty_body"),
            ("   ", "empty_body"),
            ("hello\x00world", "control_characters"),
            ("tab\there", "control_characters"),
            ("x" * 600, "too_many_segments"),
        ],
    )
    async def test_invalid_bodies_are_rejected_before_the_provider(self, harness: SmsHarness, body, code):
        harness.arrange("none")
        with pytest.raises(SmsPermanent) as e:
            await harness.gateway.send(TO, body, KEY + ":b")
        assert e.value.code == code

    async def test_bad_idempotency_key_is_rejected(self, harness: SmsHarness):
        harness.arrange("none")
        with pytest.raises(SmsPermanent) as e:
            await harness.gateway.send(TO, BODY, "has spaces and/slashes")
        assert e.value.code == "invalid_idempotency_key"

    async def test_temporary_provider_failure_is_a_temporary_sms_error(self, harness: SmsHarness):
        harness.arrange("send_temporary")
        with pytest.raises(SmsTemporary) as e:
            await harness.gateway.send(TO, BODY, KEY + ":t")
        assert isinstance(e.value, (SmsError, Temporary)) and e.value.code

    async def test_permanent_provider_rejection_is_a_permanent_sms_error(self, harness: SmsHarness):
        harness.arrange("send_permanent")
        with pytest.raises(SmsPermanent) as e:
            await harness.gateway.send(TO, BODY, KEY + ":p")
        assert isinstance(e.value, (SmsError, Permanent)) and e.value.code

    async def test_lost_response_after_sending_is_indeterminate_not_temporary(self, harness: SmsHarness):
        harness.arrange("send_indeterminate")
        with pytest.raises(SmsIndeterminate) as e:
            await harness.gateway.send(TO, BODY, KEY + ":i")
        assert isinstance(e.value, Indeterminate) and not isinstance(e.value, Temporary)

    @pytest.mark.parametrize(
        "state, expected",
        [("delivered", "delivered"), ("failed", "failed"), ("in_transit", "unknown"), ("weird", "unknown")],
    )
    async def test_delivery_reports_map_to_the_closed_vocabulary(self, harness: SmsHarness, state, expected):
        harness.arrange("none")
        report = harness.gateway.parse_delivery_report(harness.report_payload("pid-1", state))
        assert isinstance(report, DeliveryReport)
        assert report.provider_id == "pid-1" and report.state == expected
        assert report.failure_reason == ("blacklisted" if expected == "failed" else None)

    async def test_delivery_report_without_an_id_is_rejected(self, harness: SmsHarness):
        harness.arrange("none")
        with pytest.raises(SmsPermanent) as e:
            harness.gateway.parse_delivery_report({"status": "Success"})
        assert e.value.code == "bad_delivery_report"

    @pytest.mark.parametrize(
        "provider_id",
        ["", "a" * 101, "has space", "pid-1\n", "pid;1", "pid/1", "pid'1", "pid" + chr(0x202E) + "1", "pïd"],
    )
    async def test_delivery_report_with_an_id_outside_the_grammar_is_rejected(self, harness: SmsHarness, provider_id):
        harness.arrange("none")
        with pytest.raises(SmsPermanent) as e:
            harness.gateway.parse_delivery_report(harness.report_payload(provider_id, "delivered"))
        assert e.value.code == "bad_delivery_report"

    @pytest.mark.parametrize("provider_id", ["a", "a" * 100, "ATXid_0:1.2-3"])
    async def test_delivery_report_ids_at_the_edges_of_the_grammar_are_kept(self, harness: SmsHarness, provider_id):
        harness.arrange("none")
        report = harness.gateway.parse_delivery_report(harness.report_payload(provider_id, "delivered"))
        assert report.provider_id == provider_id

    @pytest.mark.parametrize(
        "raw", ["SomethingNew", "User is blacklisted, call +254711000000", "x" * 500, "blacklisted ", "unknown"]
    )
    async def test_a_failure_reason_outside_the_closed_table_is_unknown_reason(self, harness: SmsHarness, raw):
        harness.arrange("none")
        report = harness.gateway.parse_delivery_report(harness.report_payload("pid-1", "failed", raw))
        assert report.state == "failed" and report.failure_reason == UNKNOWN_REASON

    @pytest.mark.parametrize("state", ["delivered", "in_transit", "weird"])
    async def test_a_failure_reason_is_dropped_unless_the_report_failed(self, harness: SmsHarness, state):
        harness.arrange("none")
        report = harness.gateway.parse_delivery_report(harness.report_payload("pid-1", state, harness.known_reason))
        assert report.failure_reason is None

    async def test_a_failed_report_with_no_reason_carries_none(self, harness: SmsHarness):
        harness.arrange("none")
        report = harness.gateway.parse_delivery_report(harness.report_payload("pid-1", "failed", ""))
        assert report.state == "failed" and report.failure_reason is None

    def test_reasons_and_the_gateway_name_fit_what_the_database_stores(self, harness: SmsHarness):
        harness.arrange("none")
        assert re.fullmatch(r"[a-z][a-z0-9_]{0,31}", harness.gateway.name)
        assert all(re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) for code in FAILURE_REASONS)

    async def test_verify_origin_requires_the_exact_path_secret(self, harness: SmsHarness):
        harness.arrange("none")
        g = harness.gateway
        assert g.verify_origin(RequestMeta("41.90.1.2", path_secret=harness.secret)) is True
        assert g.verify_origin(RequestMeta("41.90.1.2", path_secret=harness.secret[:-1])) is False
        assert g.verify_origin(RequestMeta("41.90.1.2", path_secret=harness.secret + "x")) is False
        assert g.verify_origin(RequestMeta("41.90.1.2", path_secret=None)) is False
        assert g.verify_origin(RequestMeta("41.90.1.2", path_secret="")) is False

    async def test_healthcheck_reports_healthy_and_unhealthy_without_raising(self, harness: SmsHarness):
        harness.arrange("healthcheck_ok")
        ok = await harness.gateway.healthcheck()
        assert ok.ok is True and ok.adapter == harness.gateway.name
        harness.arrange("healthcheck_unhealthy")
        bad = await harness.gateway.healthcheck()
        assert bad.ok is False and bad.detail

    def test_results_expose_only_port_fields(self, harness: SmsHarness):
        harness.arrange("none")
        assert {f.name for f in dataclasses.fields(SmsResult)} == {"provider_id", "accepted", "cost_cents", "segments"}
        assert {f.name for f in dataclasses.fields(DeliveryReport)} == {
            "provider_id",
            "state",
            "cost_cents",
            "failure_reason",
        }
