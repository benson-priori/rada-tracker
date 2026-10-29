from datetime import UTC, datetime

import pytest

from rada.adapters.errors import RequestMeta
from rada.adapters.payments.port import PaymentPermanent
from rada.adapters.payments.sms_forwarder import SmsForwarderPaymentSource

PAYBILL = (
    "RKJ3HD7Q0P Confirmed. on 16/10/26 at 2:05 PM Ksh1,500.00 received from JOHN DOE 254711000000. "
    "Account Number KDA 123X New Utility balance is Ksh22,500.00"
)
TILL = (
    "QAB12CD3EF Confirmed. You have received Ksh500.00 from MARY WANJIKU 0722000111 on 16/10/26 at 6:38 AM. "
    "New M-PESA balance is Ksh12,000.00."
)
PAYBILL_ALT = (
    "SFX9K2L0MN Confirmed. Ksh70.00 received from PETER KAMAU 254733000222. Account Number kbz 456y "
    "on 1/1/26 at 11:59 PM. New Utility balance is Ksh70.00"
)


def test_paybill_confirmation_parses_with_account_number_and_east_africa_time():
    src = SmsForwarderPaymentSource()
    m = src.parse({"text": PAYBILL, "shortcode": "600986", "received_at": "2026-10-16T11:05:30+00:00"})
    assert m.trans_id == "RKJ3HD7Q0P" and m.amount_cents == 150_000 and m.kind == "paybill"
    assert m.account_ref == "KDA 123X" and m.payer_name == "JOHN DOE" and m.msisdn_masked == "254711***000"
    assert m.trans_time_utc == datetime(2026, 10, 16, 11, 5, tzinfo=UTC) and m.shortcode == "600986"
    assert m.raw["text"] == PAYBILL


def test_till_confirmation_parses_without_account_and_normalises_local_numbers():
    m = SmsForwarderPaymentSource().parse({"text": TILL, "shortcode": "5123456"})
    assert m.trans_id == "QAB12CD3EF" and m.amount_cents == 50_000 and m.kind == "till"
    assert m.account_ref == "" and m.payer_name == "MARY WANJIKU" and m.msisdn_masked == "254722***111"
    assert m.trans_time_utc == datetime(2026, 10, 16, 3, 38, tzinfo=UTC)


def test_alternative_paybill_layout_with_lower_case_account_and_midnight_edge():
    m = SmsForwarderPaymentSource().parse({"text": PAYBILL_ALT, "shortcode": "600986"})
    assert m.amount_cents == 7_000 and m.account_ref == "KBZ 456Y" and m.payer_name == "PETER KAMAU"
    assert m.trans_time_utc == datetime(2026, 1, 1, 20, 59, tzinfo=UTC)


@pytest.mark.parametrize(
    "text",
    [
        "Your M-PESA balance is Ksh10.00",
        "RKJ3HD7Q0P Confirmed. Ksh1,500.00 sent to JOHN DOE 254711000000 on 16/10/26 at 2:05 PM",
        "",
        "Confirmed.",
    ],
)
def test_other_mpesa_messages_are_rejected_not_misread(text):
    with pytest.raises(PaymentPermanent) as e:
        SmsForwarderPaymentSource().parse({"text": text, "shortcode": "600986"})
    assert e.value.code in ("unparseable_sms",)


async def test_stub_has_no_transport_registration_or_status_yet():
    src = SmsForwarderPaymentSource()
    with pytest.raises(PaymentPermanent) as e:
        await src.register("600986", "https://x.example/a", "https://x.example/b")
    assert e.value.code == "not_supported"
    assert src.verify_origin(RequestMeta("127.0.0.1")) is False
    assert (await src.status("RKJ3HD7Q0P", "600986")).state == "unknown"
    assert (await src.healthcheck()).ok
    assert src.ack_payload("validation", False, "x")["result"] == "rejected"
