import json
import secrets
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from rada.adapters.clock.fake import FakeClock
from rada.adapters.errors import AdapterConfigError, RequestMeta
from rada.adapters.payments import daraja as dj, select, select_one
from rada.adapters.payments.daraja import DarajaPaymentSource
from rada.adapters.payments.decorators import RetryingPaymentSource
from rada.adapters.payments.port import PaymentPermanent, PaymentTemporary, validate_callback_url
from rada.core.settings import Settings
from tests.adapters.payments.contract import (
    AT_UTC,
    CONFIRM_URL,
    SHORTCODE,
    TRANS_ID,
    VALIDATE_URL,
    PaymentSourceContract,
)
from tests.adapters.replay import SCRUBBED, RecordingTransport, ReplayTransport
from tests.adapters.sandbox import (
    RECORD,
    RECORD_REASON,
    provider_answer,
    recorded,
    replay,
    sandbox,
    save_recording,
)

CASSETTES = Path(__file__).parent / "cassettes" / "daraja"
CALLBACK_BASE = "https://api.rada.priori.co.ke"
WEBHOOK_KEY = secrets.token_urlsafe(32)
SANDBOX_ACCOUNT_FIELDS = (
    "ShortCode",
    "PartyA",
    "ConfirmationURL",
    "ValidationURL",
    "Initiator",
    "SecurityCredential",
    "NominatedNumber",
    "CallBackURL",
    "ResultURL",
    "QueueTimeOutURL",
    "StartDate",
    "EndDate",
)
PULL_CALLBACK = "https://api.rada.priori.co.ke/payments/pull/s3cr3tpath0123456789"
SANDBOX_NOMINATED = "0722000000"


def make_source(transport: ReplayTransport, clock: FakeClock | None = None, **kw: Any) -> DarajaPaymentSource:
    kw = {"webhook_key": WEBHOOK_KEY, "callback_base_url": CALLBACK_BASE, **kw}
    return DarajaPaymentSource(
        "not-a-real-consumer-key",
        "not-a-real-consumer-secret",
        "sandbox",
        initiator_name="testapi",
        security_credential="not-a-real-credential",
        clock=clock or FakeClock(),
        transport=transport,
        **kw,
    )


def confirmation(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "TransactionType": "Pay Bill",
        "TransID": TRANS_ID,
        "TransTime": "20261016140509",
        "TransAmount": "1500.00",
        "BusinessShortCode": SHORTCODE,
        "BillRefNumber": "kda  123x",
        "InvoiceNumber": "",
        "OrgAccountBalance": "49197.00",
        "ThirdPartyTransID": "",
        "MSISDN": "254711000000",
        "FirstName": "JOHN",
        "MiddleName": "",
        "LastName": "DOE",
    }
    mapping = {
        "amount": "TransAmount",
        "trans_id": "TransID",
        "trans_time": "TransTime",
        "shortcode": "BusinessShortCode",
    }
    for key, value in overrides.items():
        raw[mapping[key]] = value
    return raw


class DarajaHarness:
    good_ip = "196.201.214.200"
    bad_ip = "41.90.1.2"

    def __init__(self) -> None:
        self.transport = ReplayTransport()
        self.source = make_source(self.transport)

    def arrange(self, scenario: str) -> None:
        if scenario != "none":
            self.source = make_source(self.transport)
            self.transport.load(CASSETTES / f"{scenario}.json")

    def confirmation(self, **overrides: Any) -> Mapping[str, Any]:
        return confirmation(**overrides)

    def status_result(self, trans_id: str, state: str) -> Mapping[str, Any]:
        label = {"completed": "Completed", "reversed": "Reversed", "weird": "Fnord"}[state]
        return {
            "Result": {
                "ResultType": 0,
                "ResultCode": 0,
                "ResultDesc": "The service request is processed successfully.",
                "OriginatorConversationID": "10816-7710404-1",
                "ConversationID": "AG_20261016_0000a1b2c3",
                "TransactionID": trans_id,
                "ResultParameters": {
                    "ResultParameter": [
                        {"Key": "TransactionStatus", "Value": label},
                        {"Key": "Amount", "Value": 1500},
                        {"Key": "ReceiptNo", "Value": trans_id},
                        {"Key": "FinalisedTime", "Value": 20261016140509},
                        {"Key": "DebitPartyName", "Value": "254711***000 - John Doe"},
                    ]
                },
            }
        }

    def finish(self) -> None:
        assert self.transport.exhausted(), f"cassette not fully consumed: {len(self.transport.queue)} left"


class TestDarajaReplay(PaymentSourceContract):
    @pytest.fixture
    def harness(self) -> DarajaHarness:
        return DarajaHarness()


def test_cassettes_are_labelled_with_provenance():
    for path in CASSETTES.glob("*.json"):
        t = ReplayTransport()
        t.load(path)
        assert t.meta["source"] in ("handwritten-from-docs", "sandbox", "production"), path.name


def test_confirmation_parse_details_specific_to_daraja():
    src = make_source(ReplayTransport())
    m = src.parse(confirmation())
    assert m.kind == "paybill" and m.msisdn_masked == "254711***000" and m.payer_name == "JOHN DOE"
    assert (
        src.parse(confirmation() | {"FirstName": " John ", "MiddleName": "K", "LastName": "Doe"}).payer_name
        == "John K Doe"
    )
    assert m.trans_time_utc == AT_UTC
    till = src.parse(confirmation() | {"TransactionType": "Buy Goods", "BillRefNumber": ""})
    assert till.kind == "till" and till.account_ref == ""
    hashed = src.parse(confirmation() | {"MSISDN": "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6", "TransAmount": 1500})
    assert hashed.msisdn_masked == "a1b2c3d4..." and hashed.amount_cents == 150_000
    assert src.parse(confirmation() | {"TransactionType": "Something"}).kind == "unknown"


def test_amounts_arrive_as_strings_numbers_or_decimals_but_never_through_floats_rounding():
    from decimal import Decimal

    src = make_source(ReplayTransport())
    assert src.parse(confirmation(amount="0.01")).amount_cents == 1
    assert src.parse(confirmation(amount=Decimal("1234.56"))).amount_cents == 123_456
    assert src.parse(confirmation(amount=1234.56)).amount_cents == 123_456
    assert src.parse(confirmation(amount=70)).amount_cents == 7_000
    assert src.parse(confirmation(amount="70.5")).amount_cents == 7_050


def test_validation_acks_carry_the_provider_codes_and_confirmation_ack_is_fixed():
    src = make_source(ReplayTransport())
    assert src.ack_payload("confirmation") == {"ResultCode": 0, "ResultDesc": "Success"}
    assert src.ack_payload("validation") == {"ResultCode": "0", "ResultDesc": "Accepted"}
    assert src.ack_payload("validation", False, "invalid_account") == {
        "ResultCode": "C2B00012",
        "ResultDesc": "Rejected",
    }
    assert src.ack_payload("validation", False, "invalid_amount")["ResultCode"] == "C2B00013"
    assert src.ack_payload("validation", False, "anything-else")["ResultCode"] == "C2B00016"


@pytest.mark.parametrize(
    "bad, words",
    [
        ("https://api.rada.priori.co.ke/mpesa/c2b/600986/x", ["mpesa"]),
        ("https://api.rada.priori.co.ke/c2b/safaricom/x", ["safaricom"]),
        ("https://api.rada.priori.co.ke/c2b/query/x", ["query"]),
        ("https://api.rada.priori.co.ke/M-Pesa/sql/x", ["m-pesa", "sql"]),
    ],
)
async def test_register_refuses_urls_with_words_the_provider_rejects_without_calling_it(bad, words):
    t = ReplayTransport()
    src = make_source(t)
    with pytest.raises(PaymentPermanent) as e:
        await src.register(SHORTCODE, bad, VALIDATE_URL)
    assert e.value.code == "invalid_callback_url" and e.value.detail == {"words": words}
    with pytest.raises(PaymentPermanent):
        await src.register(SHORTCODE, CONFIRM_URL, bad)
    assert t.played == [] and src.token_fetches == 0
    assert validate_callback_url(CONFIRM_URL, dj.FORBIDDEN_URL_WORDS) == CONFIRM_URL


async def test_token_is_cached_until_near_expiry_and_refetched_after():
    clock = FakeClock()
    t = ReplayTransport()
    t.load(CASSETTES / "token_cached_then_refreshed.json")
    src = make_source(t, clock)
    await src.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
    await src.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
    assert src.token_fetches == 1
    clock.advance(3599 - 30)
    await src.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
    assert src.token_fetches == 2 and t.exhausted()


async def test_bearer_rejection_clears_the_cache_and_is_temporary_so_retry_refetches():
    t = ReplayTransport()
    t.load(CASSETTES / "register_401_then_ok.json")
    src = make_source(t)
    with pytest.raises(PaymentTemporary) as e:
        await src.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
    assert e.value.code == "token_rejected"
    reg = await src.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
    assert reg.accepted and src.token_fetches == 2 and t.exhausted()


async def test_provider_4xx_keeps_the_machine_codes_and_drops_the_provider_prose():
    t = ReplayTransport()
    t.load(CASSETTES / "register_permanent.json")
    src = make_source(t)
    with pytest.raises(PaymentPermanent) as e:
        await src.register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)
    assert e.value.code == "provider_rejected"
    assert e.value.detail["errorCode"] == "400.003.01" and e.value.detail["requestId"] == "2222-2"
    assert "errorMessage" not in e.value.detail, "an unbounded provider string must not enter a logged error"
    assert "Invalid" not in str(e.value) and "Invalid" not in str(e.value.detail)


async def test_status_query_is_asynchronous_and_returns_pending_with_a_query_reference():
    t = ReplayTransport()
    t.load(CASSETTES / "status_ok.json")
    src = make_source(t)
    st = await src.status(TRANS_ID, SHORTCODE)
    assert st.state == "pending" and st.query_ref == "AG_20261016_0000a1b2c3" and st.amount_cents is None
    assert t.exhausted()
    sent = json.loads(t.played[-1].content)
    assert sent["ResultURL"] == f"{CALLBACK_BASE}/payments/status/result/{dj.status_path_secret(WEBHOOK_KEY, 'result')}"
    assert sent["QueueTimeOutURL"] == (
        f"{CALLBACK_BASE}/payments/status/timeout/{dj.status_path_secret(WEBHOOK_KEY, 'timeout')}"
    )


@pytest.mark.parametrize("missing", ["webhook_key", "callback_base_url"])
async def test_status_without_the_webhook_key_or_the_callback_base_is_not_configured(missing):
    src = make_source(ReplayTransport(), **{missing: None})
    with pytest.raises(PaymentPermanent) as e:
        await src.status(TRANS_ID, SHORTCODE)
    assert e.value.code == "status_not_configured"


def test_a_callback_base_safaricom_would_refuse_stops_the_source_at_start_up():
    with pytest.raises(AdapterConfigError) as e:
        make_source(ReplayTransport(), callback_base_url="https://mpesa.rada.example")
    assert e.value.code == "bad_callback_base_url"


async def test_status_requires_initiator_configuration():
    src = DarajaPaymentSource("k-not-real", "s-not-real", "sandbox", transport=ReplayTransport())
    with pytest.raises(PaymentPermanent) as e:
        await src.status(TRANS_ID, SHORTCODE)
    assert e.value.code == "status_not_configured"


def test_status_result_parsing_handles_amounts_failed_queries_and_timeouts():
    src = make_source(ReplayTransport())
    h = DarajaHarness()
    st = src.parse_status_result(h.status_result(TRANS_ID, "completed"))
    assert st.amount_cents == 150_000 and st.query_ref == "AG_20261016_0000a1b2c3" and st.raw
    failed = {
        "Result": {
            "ResultType": 0,
            "ResultCode": 2001,
            "ResultDesc": "The initiator information is invalid.",
            "TransactionID": TRANS_ID,
            "ConversationID": "AG_x",
        }
    }
    assert src.parse_status_result(failed).state == "unknown" and src.unknown_states == 1
    timeout = {
        "Result": {
            "ResultType": 1,
            "ResultCode": 1,
            "ResultDesc": "The service request timed out.",
            "TransactionID": TRANS_ID,
        }
    }
    assert src.parse_status_result(timeout).state == "unknown"
    with pytest.raises(PaymentPermanent) as e:
        src.parse_status_result({"Result": {"ResultCode": 0}})
    assert e.value.code == "bad_status_result"


def test_ip_allowlist_defaults_to_the_published_ranges_and_can_be_overridden():
    src = make_source(ReplayTransport())
    assert all(src.verify_origin(RequestMeta(ip)) for ip in dj.DEFAULT_IP_ALLOWLIST)
    assert src.verify_origin(RequestMeta("196.201.214.1")) is False and src.origin_rejected == 1
    custom = make_source(ReplayTransport(), ip_allowlist=["196.201.215.0/24", "2c0f:fe38:2000::/48", "41.90.64.10"])
    assert custom.verify_origin(RequestMeta("196.201.215.9")) and custom.verify_origin(RequestMeta("41.90.64.10"))
    assert custom.verify_origin(RequestMeta("2c0f:fe38:2000::1"))
    assert custom.verify_origin(RequestMeta("196.201.214.200")) is False
    with pytest.raises(PaymentPermanent):
        make_source(ReplayTransport(), ip_allowlist=["not-an-ip"])


@pytest.mark.parametrize(
    "network",
    [
        "0.0.0.0/0",
        "::/0",
        "196.0.0.0/8",
        "196.201.0.0/23",
        "2c0f:fe38::/32",
        "10.0.0.0/8",
        "192.168.1.0/24",
        "100.64.0.0/10",
        "127.0.0.1",
        "::1",
        "fc00::/64",
        "::ffff:10.0.0.1",
    ],
)
def test_the_allowlist_refuses_a_private_loopback_or_wide_network_so_no_neighbour_passes_as_safaricom(network):
    with pytest.raises(PaymentPermanent) as e:
        make_source(ReplayTransport(), ip_allowlist=["196.201.214.200", network])
    assert e.value.code == "invalid_allowlist"


def test_select_builds_every_named_source_and_refuses_unknown_or_unconfigured_ones():
    s = Settings(payment_sources=["fake", "sms_forwarder"], _env_file=None)
    sources = select(s)
    assert set(sources) == {"fake", "sms_forwarder"} and all(
        isinstance(v, RetryingPaymentSource) for v in sources.values()
    )
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(payment_sources=["daraja"], _env_file=None))
    assert e.value.code == "missing_setting"
    with pytest.raises(AdapterConfigError) as e:
        select_one(Settings(_env_file=None), "paypal")
    assert "daraja, fake, none, sms_forwarder" in str(e.value)
    with pytest.raises(AdapterConfigError):
        select(Settings(payment_sources=[], _env_file=None))
    configured = Settings(
        payment_sources=["daraja"],
        daraja_consumer_key="k-not-real",
        daraja_consumer_secret="s-not-real",
        daraja_ip_allowlist="41.90.64.10, 196.201.215.0/24",
        _env_file=None,
    )
    d = select(configured)["daraja"]
    assert d.name == "daraja" and d.inner.client.base_url.host == "sandbox.safaricom.co.ke"
    assert d.verify_origin(RequestMeta("196.201.215.4")) is True
    with pytest.raises(PaymentPermanent) as e:
        select(configured.model_copy(update={"daraja_ip_allowlist": "41.90.64.10, 0.0.0.0/0"}))
    assert e.value.code == "invalid_allowlist", "env-check builds the source the same way, so it reports this too"


def test_every_selected_source_gets_the_amount_ceiling_so_no_caller_can_forget_it():
    s = Settings(
        payment_sources=["daraja", "fake", "sms_forwarder"],
        daraja_consumer_key="k-not-real",
        daraja_consumer_secret="s-not-real",
        payments_max_amount_cents=150_000,
        _env_file=None,
    )
    sources = select(s)
    for name, source in sources.items():
        assert source.inner.max_amount_cents == 150_000, name
    over = confirmation(amount="1500.01")
    with pytest.raises(PaymentPermanent) as e:
        sources["daraja"].parse(over)
    assert e.value.code == "amount_out_of_range" and e.value.detail == {"amount_cents": 150_001}
    assert sources["daraja"].parse(confirmation(amount="1500.00")).amount_cents == 150_000


def test_hosts_are_fixed_per_environment_and_allowlisted():
    assert {"sandbox.safaricom.co.ke", "api.safaricom.co.ke"} == dj.ALLOW
    prod = DarajaPaymentSource("k-not-real", "s-not-real", "production", transport=ReplayTransport())
    assert prod.client.base_url.host == "api.safaricom.co.ke"
    with pytest.raises(AdapterConfigError):
        DarajaPaymentSource("k-not-real", "s-not-real", "staging", transport=ReplayTransport())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "code, ok",
    [("0", True), ("00000000", True), ("", False), ("1", False), ("0001", False), ("500.003.1001", False)],
)
def test_success_is_any_all_zero_response_code_because_the_wire_differs_from_the_docs(code, ok):
    assert dj.accepted_code(code) is ok


async def test_a_registration_answered_with_eight_zeros_is_accepted():
    t = ReplayTransport()
    t.load(CASSETTES / "register_ok.json")
    t.queue[-1]["response"]["json"]["ResponseCode"] = "00000000"
    assert (await make_source(t).register(SHORTCODE, CONFIRM_URL, VALIDATE_URL)).accepted


async def _sandbox_scenario(
    src: DarajaPaymentSource, scenario: str, shortcode: str, nominated: str = SANDBOX_NOMINATED
) -> None:
    if scenario == "healthcheck_ok":
        assert (await src.healthcheck()).ok
    elif scenario == "register_ok":
        confirm, validate = (u.replace(SHORTCODE, shortcode) for u in (CONFIRM_URL, VALIDATE_URL))
        assert (await src.register(shortcode, confirm, validate)).accepted
    elif scenario == "pull_register_ok":
        assert (await src.pull_register(shortcode, nominated, PULL_CALLBACK)).shortcode == shortcode
    elif scenario == "pull_query_ok":
        end = src.clock.now()
        page = await src.pull(shortcode, end - timedelta(hours=47), end)
        assert page.next_offset is None or page.lines or page.refused
    else:
        st = await src.status(TRANS_ID, shortcode)
        assert st.state == "pending" and st.query_ref


def _scrub_statement_rows(t: RecordingTransport) -> None:
    """A pull answer lists each payer's number inside its rows, below where the recorder scrubs; keep only presence."""
    for interaction in t.interactions:
        rows = interaction["response"].get("json", {}).get("Response")
        for row in [r for item in rows or [] for r in (item if isinstance(item, list) else [item])]:
            if isinstance(row, dict) and "msisdn" in row:
                row["msisdn"] = SCRUBBED


async def _record(scenario: str, s: dict[str, str]) -> None:
    t = RecordingTransport(scrub_fields=SANDBOX_ACCOUNT_FIELDS)
    src = DarajaPaymentSource(
        s["RADA_DARAJA_CONSUMER_KEY"],
        s["RADA_DARAJA_CONSUMER_SECRET"],
        "sandbox",
        initiator_name=s.get("RADA_DARAJA_INITIATOR_NAME"),
        security_credential=s.get("RADA_DARAJA_SECURITY_CREDENTIAL"),
        webhook_key=WEBHOOK_KEY,
        callback_base_url=CALLBACK_BASE,
        transport=t,
    )
    nominated = s.get("RADA_DARAJA_PULL_NOMINATED_NUMBER", SANDBOX_NOMINATED)
    try:
        with provider_answer(scenario):
            await _sandbox_scenario(src, scenario, s["RADA_DARAJA_SANDBOX_SHORTCODE"], nominated)
    finally:
        await src.aclose()
    _scrub_statement_rows(t)
    token = src._token
    secrets = [s["RADA_DARAJA_CONSUMER_KEY"], s["RADA_DARAJA_CONSUMER_SECRET"], token]
    save_recording(
        t, CASSETTES / f"sandbox_{scenario}.json", [*secrets, s.get("RADA_DARAJA_SECURITY_CREDENTIAL"), nominated]
    )


DARAJA_APP = ("RADA_DARAJA_CONSUMER_KEY", "RADA_DARAJA_CONSUMER_SECRET", "RADA_DARAJA_SANDBOX_SHORTCODE")


@pytest.mark.skipif(not RECORD, reason=RECORD_REASON)
async def test_record_sandbox_token_and_registration():
    s = sandbox(*DARAJA_APP)
    for scenario in ("healthcheck_ok", "register_ok"):
        await _record(scenario, s)


@pytest.mark.skipif(not RECORD, reason=RECORD_REASON)
async def test_record_sandbox_status_query():
    await _record("status_ok", sandbox(*DARAJA_APP, "RADA_DARAJA_INITIATOR_NAME", "RADA_DARAJA_SECURITY_CREDENTIAL"))


@pytest.mark.skipif(not RECORD, reason=RECORD_REASON)
async def test_record_sandbox_pull_registration_and_query():
    s = sandbox(*DARAJA_APP, "RADA_DARAJA_PULL_NOMINATED_NUMBER")
    for scenario in ("pull_register_ok", "pull_query_ok"):
        await _record(scenario, s)


async def test_sandbox_recordings_replay_through_the_adapter():
    for scenario, path in recorded(CASSETTES).items():
        t = replay(path)
        await _sandbox_scenario(make_source(t), scenario, SHORTCODE)
        assert t.exhausted(), path.name
