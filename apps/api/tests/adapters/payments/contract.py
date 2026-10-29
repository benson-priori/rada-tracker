import dataclasses
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Protocol

import pytest

from rada.adapters.errors import RequestMeta
from rada.adapters.payments.port import (
    PaymentIndeterminate,
    PaymentMessage,
    PaymentPermanent,
    PaymentSource,
    PaymentStatus,
    PaymentTemporary,
    Registration,
)

SHORTCODE = "600986"
CONFIRM_URL = "https://api.rada.priori.co.ke/payments/c2b/600986/s3cr3tpath0123456789"
VALIDATE_URL = "https://api.rada.priori.co.ke/payments/c2b/600986/s3cr3tpath0123456789/validate"
TRANS_ID = "RKJ3HD7Q0P"
AT_UTC = datetime(2026, 10, 16, 11, 5, 9, tzinfo=UTC)


class PaymentHarness(Protocol):
    source: PaymentSource
    good_ip: str
    bad_ip: str

    def arrange(self, scenario: str) -> None: ...

    def confirmation(self, **overrides: Any) -> Mapping[str, Any]: ...

    def status_result(self, trans_id: str, state: str) -> Mapping[str, Any]: ...

    def finish(self) -> None: ...


class PaymentSourceContract:
    @pytest.fixture(autouse=True)
    def _finish(self, harness: PaymentHarness):
        yield
        harness.finish()

    async def test_register_returns_an_accepted_registration_with_a_provider_reference(self, harness: PaymentHarness):
        harness.arrange("register_ok")
        reg = await harness.source.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
        assert isinstance(reg, Registration) and reg.accepted and reg.shortcode == SHORTCODE
        assert reg.confirmation_url == CONFIRM_URL and reg.validation_url == VALIDATE_URL

    @pytest.mark.parametrize(
        "url", ["http://api.rada.priori.co.ke/payments/c2b/x", "https://user:pw@api.rada.priori.co.ke/x", "ftp://x", ""]
    )
    async def test_register_rejects_unsafe_callback_urls_before_calling_the_provider(
        self, harness: PaymentHarness, url
    ):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            await harness.source.register(SHORTCODE, url, VALIDATE_URL)
        assert e.value.code == "invalid_callback_url"

    async def test_register_temporary_failure_is_temporary(self, harness: PaymentHarness):
        harness.arrange("register_temporary")
        with pytest.raises(PaymentTemporary):
            await harness.source.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)

    async def test_register_rejection_is_permanent(self, harness: PaymentHarness):
        harness.arrange("register_permanent")
        with pytest.raises(PaymentPermanent):
            await harness.source.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)

    def test_parse_normalises_every_field_and_keeps_the_raw_payload(self, harness: PaymentHarness):
        harness.arrange("none")
        raw = harness.confirmation()
        m = harness.source.parse(raw)
        assert isinstance(m, PaymentMessage)
        assert m.trans_id == TRANS_ID and m.amount_cents == 150_000 and m.shortcode == SHORTCODE
        assert m.trans_time_utc == AT_UTC and m.trans_time_utc.tzinfo is UTC
        assert m.account_ref == "KDA 123X" and m.payer_name == "JOHN DOE"
        assert m.msisdn_masked and "254711000000" not in m.msisdn_masked and m.msisdn_masked.endswith("000")
        assert m.kind in ("paybill", "till", "unknown") and m.raw == dict(raw)

    @pytest.mark.parametrize(
        "amount", ["1e2", "100,00", "-100", "0", "0.00", "100.001", "abc", "", None, True, "1 000"]
    )
    def test_parse_rejects_every_amount_outside_the_strict_grammar(self, harness: PaymentHarness, amount):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            harness.source.parse(harness.confirmation(amount=amount))
        assert e.value.code == "invalid_amount"

    def test_parse_rejects_amounts_above_the_configured_maximum(self, harness: PaymentHarness):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            harness.source.parse(harness.confirmation(amount="999999.00"))
        assert e.value.code == "amount_out_of_range"

    @pytest.mark.parametrize("trans_id", ["", "abc", "RKJ3 HD7Q0P", "x" * 40, None])
    def test_parse_rejects_bad_transaction_ids(self, harness: PaymentHarness, trans_id):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            harness.source.parse(harness.confirmation(trans_id=trans_id))
        assert e.value.code == "invalid_trans_id"

    def test_parse_rejects_bad_times_and_shortcodes(self, harness: PaymentHarness):
        harness.arrange("none")
        with pytest.raises(PaymentPermanent) as e:
            harness.source.parse(harness.confirmation(trans_time="garbage"))
        assert e.value.code == "invalid_trans_time"
        with pytest.raises(PaymentPermanent) as e:
            harness.source.parse(harness.confirmation(shortcode="12"))
        assert e.value.code == "invalid_shortcode"

    def test_verify_origin_fails_closed(self, harness: PaymentHarness):
        harness.arrange("none")
        s = harness.source
        assert s.verify_origin(RequestMeta(harness.good_ip)) is True
        assert s.verify_origin(RequestMeta(harness.bad_ip)) is False
        assert s.verify_origin(RequestMeta("")) is False
        assert s.verify_origin(RequestMeta("not-an-ip")) is False
        assert s.verify_origin(RequestMeta("10.0.0.1, " + harness.good_ip)) is False

    def test_ack_payloads_are_provider_shaped_dicts_for_both_outcomes(self, harness: PaymentHarness):
        harness.arrange("none")
        s = harness.source
        for kind in ("confirmation", "validation"):
            ok = s.ack_payload(kind)
            assert isinstance(ok, dict) and ok
        rejected = s.ack_payload("validation", accept=False, reason="invalid_account")
        assert isinstance(rejected, dict) and rejected != s.ack_payload("validation")

    async def test_status_returns_a_state_from_the_closed_vocabulary(self, harness: PaymentHarness):
        harness.arrange("status_ok")
        st = await harness.source.status(TRANS_ID, SHORTCODE)
        assert isinstance(st, PaymentStatus) and st.trans_id == TRANS_ID
        assert st.state in ("completed", "reversed", "pending", "failed", "unknown")

    @pytest.mark.parametrize(
        "state, expected", [("completed", "completed"), ("reversed", "reversed"), ("weird", "unknown")]
    )
    def test_status_results_map_to_the_closed_vocabulary(self, harness: PaymentHarness, state, expected):
        harness.arrange("none")
        st = harness.source.parse_status_result(harness.status_result(TRANS_ID, state))
        assert st.trans_id == TRANS_ID and st.state == expected

    async def test_healthcheck_reports_healthy_and_unhealthy_without_raising(self, harness: PaymentHarness):
        harness.arrange("healthcheck_ok")
        ok = await harness.source.healthcheck()
        assert ok.ok is True and ok.adapter == harness.source.name
        harness.arrange("healthcheck_unhealthy")
        bad = await harness.source.healthcheck()
        assert bad.ok is False and bad.detail

    def test_results_expose_only_port_fields(self, harness: PaymentHarness):
        harness.arrange("none")
        assert {f.name for f in dataclasses.fields(PaymentMessage)} == {
            "trans_id",
            "amount_cents",
            "trans_time_utc",
            "shortcode",
            "account_ref",
            "msisdn_masked",
            "payer_name",
            "raw",
            "kind",
        }
        assert {f.name for f in dataclasses.fields(PaymentStatus)} == {
            "trans_id",
            "state",
            "amount_cents",
            "query_ref",
            "raw",
        }
        assert {f.name for f in dataclasses.fields(Registration)} == {
            "shortcode",
            "confirmation_url",
            "validation_url",
            "provider_ref",
            "accepted",
        }

    def test_indeterminate_class_exists_for_lost_responses(self, harness: PaymentHarness):
        harness.arrange("none")
        assert issubclass(PaymentIndeterminate, PaymentSource.__mro__[0].__class__) is False
        assert PaymentIndeterminate.code == "payment_indeterminate"
