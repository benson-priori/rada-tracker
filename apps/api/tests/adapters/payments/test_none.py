from datetime import timedelta

import pytest

from rada.adapters.cli import selected_adapters
from rada.adapters.errors import AdapterConfigError, RequestMeta
from rada.adapters.payments import NoPaymentSource, select, select_one, select_statement_source
from rada.adapters.payments.decorators import RetryingPaymentSource, RetryingStatementSource
from rada.adapters.payments.port import PaymentPermanent
from rada.core.settings import Settings
from tests.adapters.payments.contract import SHORTCODE, TRANS_ID
from tests.adapters.payments.statement_contract import END, START

OFF = Settings(payment_sources=["none"], _env_file=None)


async def test_select_builds_it_as_the_only_source_and_as_the_statement_source():
    sources = select(OFF)
    assert set(sources) == {"none"} and isinstance(sources["none"], RetryingPaymentSource)
    assert sources["none"].verify_origin(RequestMeta("127.0.0.1")) is False
    statement = select_statement_source(OFF)
    assert isinstance(statement, RetryingStatementSource) and statement.name == "none"
    page = await statement.pull(SHORTCODE, START, END)
    assert page.lines == () and page.next_offset is None


@pytest.mark.parametrize("names", [["none", "fake"], ["daraja", "none"], ["none", "sms_forwarder"]])
def test_naming_it_with_another_source_is_refused_since_payments_cannot_be_both_off_and_on(names):
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(payment_sources=names, _env_file=None))
    assert e.value.code == "payments_off_with_a_source"


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "196.201.214.200", "", "not-an-ip"])
def test_no_caller_passes_as_a_provider_and_each_refusal_is_counted(ip):
    src = NoPaymentSource()
    assert src.verify_origin(RequestMeta(ip)) is False
    assert src.verify_origin(RequestMeta(ip)) is False
    assert src.origin_rejected == 2


async def test_every_inbound_call_and_every_call_out_is_refused():
    src = NoPaymentSource()
    confirmation = {"trans_id": TRANS_ID, "amount": "1500.00", "shortcode": SHORTCODE}
    refused = [
        lambda: src.parse(confirmation),
        lambda: src.parse_status_result({"trans_id": TRANS_ID, "state": "completed"}),
    ]
    for call in refused:
        with pytest.raises(PaymentPermanent) as e:
            call()
        assert e.value.code == "payments_off"
    for call in (
        src.register(SHORTCODE, "https://api.example.test/c", "https://api.example.test/v"),
        src.status(TRANS_ID, SHORTCODE),
    ):
        with pytest.raises(PaymentPermanent) as e:
            await call
        assert e.value.code == "payments_off"
    assert src.ack_payload("confirmation", accept=True)["result"] == "rejected"
    assert src.ack_payload("validation", accept=True)["result"] == "rejected"


async def test_the_statement_is_empty_but_a_bad_window_or_shortcode_is_still_refused():
    src = NoPaymentSource()
    page = await src.pull(SHORTCODE, START, END, offset=0)
    assert page.lines == () and page.next_offset is None and page.refused == 0
    with pytest.raises(PaymentPermanent) as e:
        await src.pull(SHORTCODE, START, START + timedelta(hours=49))
    assert e.value.code == "pull_window_invalid"
    with pytest.raises(PaymentPermanent) as e:
        await src.pull("12", START, END)
    assert e.value.code == "invalid_shortcode"


async def test_health_is_ok_and_says_payments_are_off():
    health = await NoPaymentSource().healthcheck()
    assert health.ok and health.adapter == "none" and health.detail == "payments off"


def production(*names: str) -> Settings:
    return Settings(
        environment="production",
        payment_sources=list(names),
        geocoder="none",
        breached_password_checker="hibp",
        _env_file=None,
    )


ENTRY_POINTS = {
    "select": select,
    "select_one": lambda s: select_one(s, "fake"),
    "select_statement_source": select_statement_source,
    "env_check": selected_adapters,
}


@pytest.mark.parametrize("entry", ENTRY_POINTS.values(), ids=ENTRY_POINTS.keys())
@pytest.mark.parametrize("names", [["fake"], ["sms_forwarder", "fake"]])
def test_production_refuses_the_fake_through_every_way_it_is_built(entry, names):
    """The fake trusts loopback callers, so on the shared droplet any local process could post a C2B to it."""
    with pytest.raises(AdapterConfigError) as e:
        entry(production(*names))
    assert e.value.code == "fake_payment_source_in_production"
    assert "RADA_PAYMENT_SOURCES=daraja" in str(e.value) and "none" in str(e.value)


@pytest.mark.parametrize("environment", ["dev", "test", "test-drive", "staging"])
def test_every_other_environment_still_builds_the_fake(environment):
    s = Settings(environment=environment, payment_sources=["fake"], _env_file=None)
    assert set(select(s)) == {"fake"}
    assert select_statement_source(s).name == "fake"


async def test_production_with_payments_off_builds_none_everywhere():
    s = production("none")
    assert set(select(s)) == {"none"}
    assert select_statement_source(s).name == "none"
    assert any(getattr(a, "name", None) == "none" for a in selected_adapters(s))
