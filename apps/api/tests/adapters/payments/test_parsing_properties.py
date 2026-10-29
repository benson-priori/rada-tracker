import contextlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from rada.adapters.payments.port import (
    PaymentPermanent,
    PaymentSource,
    amount_to_cents,
    decode_json,
    mask_msisdn,
    nairobi_compact_to_utc,
    utc_to_nairobi_compact,
)
from tests.adapters.payments.test_daraja import make_source
from tests.adapters.replay import ReplayTransport

START = datetime(2020, 1, 1, tzinfo=UTC)
SECONDS_IN_15_YEARS = 15 * 366 * 24 * 3600


@settings(max_examples=300, deadline=None)
@given(st.integers(min_value=0, max_value=SECONDS_IN_15_YEARS))
def test_trans_time_round_trips_through_nairobi_compact_form(offset):
    at = START + timedelta(seconds=offset)
    assert nairobi_compact_to_utc(utc_to_nairobi_compact(at)) == at


@settings(max_examples=300, deadline=None)
@given(st.integers(min_value=1, max_value=99_999_999_999_99))
def test_cents_round_trip_through_the_string_form_the_provider_sends(cents):
    text = f"{cents // 100}.{cents % 100:02d}"
    assert amount_to_cents(text) == cents
    assert amount_to_cents(Decimal(text)) == cents
    if cents % 100 == 0:
        assert amount_to_cents(cents // 100) == cents


@settings(max_examples=300, deadline=None)
@given(st.integers(min_value=1, max_value=999_999_999_99))
def test_floats_from_a_naive_json_parser_still_give_exact_cents_below_a_billion(cents):
    value = float(f"{cents // 100}.{cents % 100:02d}")
    assert amount_to_cents(value) == cents


@settings(max_examples=200, deadline=None)
@given(st.text(min_size=0, max_size=20).filter(lambda s: not s.strip().replace(".", "", 1).isdigit()))
def test_non_numeric_text_is_always_rejected(text):
    with pytest.raises(PaymentPermanent):
        amount_to_cents(text)


@settings(max_examples=200, deadline=None)
@given(st.from_regex(r"\A254[17]\d{8}\Z"))
def test_masked_msisdn_never_contains_the_full_number(msisdn):
    masked = mask_msisdn(msisdn)
    assert msisdn not in masked and masked.startswith(msisdn[:6]) and masked.endswith(msisdn[-3:]) and "***" in masked


@pytest.mark.parametrize("text", ["20261016140509", "20200229000000"])
def test_known_times_convert_from_east_africa_time(text):
    at = nairobi_compact_to_utc(text)
    assert at.tzinfo is UTC and at.hour == (int(text[8:10]) - 3) % 24


@pytest.mark.parametrize("text", ["20261316140509", "2026101614050", "20261016250000", "", None, "2026-10-16 14:05:09"])
def test_impossible_or_malformed_times_are_rejected(text):
    with pytest.raises(PaymentPermanent) as e:
        nairobi_compact_to_utc(text)
    assert e.value.code == "invalid_trans_time"


CONFIRMATION = {
    "TransactionType": "Pay Bill",
    "TransID": "RKTQDM7W6S",
    "TransTime": "20261016140509",
    "TransAmount": "100.00",
    "BusinessShortCode": "600984",
    "BillRefNumber": "KDA123X",
    "MSISDN": "254708374149",
    "FirstName": "John",
    "MiddleName": "",
    "LastName": "Doe",
}
_LEAF = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.decimals(allow_nan=True, allow_infinity=True),
    st.text(max_size=40),
    st.sampled_from(["NaN", "Infinity", "1e400", "-0", "1e-400", ""]),
)
_VALUE = st.recursive(_LEAF, lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=5), c, max_size=3))
_SOURCE: list[PaymentSource] = []


def _daraja() -> PaymentSource:
    if not _SOURCE:
        _SOURCE.append(make_source(ReplayTransport()))
    return _SOURCE[0]


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.dictionaries(st.sampled_from(sorted(CONFIRMATION)), _VALUE, max_size=10))
def test_a_confirmation_either_parses_or_is_payment_permanent(overrides):
    """`PaymentIntake.judge` marks `PaymentPermanent` unparseable and lets anything else escape, which leaves the
    row `new` for the sweeper to fail on every pass. So no field value, however hostile, may raise anything else."""
    with contextlib.suppress(PaymentPermanent):
        _daraja().parse({**CONFIRMATION, **overrides})


@pytest.mark.parametrize(
    "raw",
    [b'{"TransAmount": 1e400}', b'{"TransAmount": NaN}', b'{"TransAmount": -Infinity}', b"[]", bytes([0xFF]), b""],
)
def test_a_hostile_body_either_parses_or_is_payment_permanent(raw):
    with contextlib.suppress(PaymentPermanent):
        _daraja().parse(decode_json(raw))
