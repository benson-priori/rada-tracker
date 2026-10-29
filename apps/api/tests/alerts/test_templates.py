import re
import unicodedata
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from rada.adapters.sms.port import gsm7_units, segments
from rada.adapters.validation import lure
from rada.alerts import templates
from rada.alerts.templates import (
    CATALOGUE,
    MAX_SEGMENTS,
    Day,
    Digits,
    Money,
    RenderRefused,
    Template,
    Text,
    check_catalogue,
    render,
)

PROCS = Path(__file__).resolve().parents[2] / "db" / "procs"
PAYBILL = "4123456"
"""Seven digits, as Rada's paybill may be: a run the phone check passes over only because its kind vetted it."""

TYPICAL = {
    "alert.no_payment": {
        "alert_id": "6f1c2d3e-0000-4000-8000-000000000001",
        "kind": "no_payment",
        "severity": "warning",
        "title": "KDA 123X: no M-Pesa on the trip that ended at 14:05",
        "body": "No fare was paid by M-Pesa on this trip.",
        "plate": "KDA 123X",
    },
    "alert.low_payment": {
        "title": "KDA 123X: low M-Pesa on the trip that ended at 14:05",
        "body": "M-Pesa takings were under 50 % of what this route usually takes at this time.",
        "plate": "KDA 123X",
    },
    "alert.payment_target_missing": {
        "title": "KDA 123X: no till or paybill set, so fares cannot be checked",
        "body": "Trips are recorded, but payments cannot be matched to them until a till or paybill is set.",
        "plate": "KDA 123X",
    },
    "install.vehicle_live": {"tenant_id": "6f1c2d3e-0000-4000-8000-000000000002", "plate": "KDA 123X"},
    **{
        f"billing.{name}": {"account": "482918", "amount_cents": 1_250_000, "due_on": "2026-11-08", "paybill": PAYBILL}
        for name in ("invoice_issued", "invoice_due_soon", "invoice_due")
    },
    "billing.invoice_overdue": {
        "account": "482918",
        "amount_cents": 1_250_000,
        "due_on": "2026-11-08",
        "paybill": PAYBILL,
        "pause_on": "2026-11-22",
    },
    "billing.features_paused": {"account": "482918", "amount_cents": 1_250_050, "paybill": PAYBILL},
}

EXPECTED = {
    "alert.no_payment": "Rada alert: KDA 123X: no M-Pesa on the trip that ended at 14:05. "
    "No fare was paid by M-Pesa on this trip.",
    "alert.low_payment": "Rada: KDA 123X: low M-Pesa on the trip that ended at 14:05. "
    "M-Pesa takings were under 50 % of what this route usually takes at this time.",
    "alert.payment_target_missing": "Rada: KDA 123X: no till or paybill set, so fares cannot be checked. "
    "Trips are recorded, but payments cannot be matched to them until a till or paybill is set.",
    "install.vehicle_live": "Rada: tracking is live on KDA 123X. Open the Rada app to see it on the map.",
    "billing.invoice_issued": "Rada: your invoice of KSh 12,500 is ready, due on 8 Nov. "
    "Pay by M-Pesa to paybill 4123456, account 482918.",
    "billing.invoice_due_soon": "Rada reminder: KSh 12,500 is due on 8 Nov. "
    "Pay by M-Pesa to paybill 4123456, account 482918.",
    "billing.invoice_due": "Rada: KSh 12,500 is due today, 8 Nov. Pay by M-Pesa to paybill 4123456, account 482918.",
    "billing.invoice_overdue": "Rada: KSh 12,500 is due now, unpaid since 8 Nov. "
    "Pay by M-Pesa to paybill 4123456, account 482918. Features drop to Basic on 22 Nov.",
    "billing.features_paused": "Rada: your account is on Basic features until KSh 12,500.50 is paid. "
    "Pay by M-Pesa to paybill 4123456, account 482918.",
}

ZERO_WIDTH, BIDI_OVERRIDE, EN_DASH = chr(0x200B), chr(0x202E), chr(0x2013)
FULL_WIDTH = "".join(chr(0xFF10 + int(d)) for d in "0712345678")
ARABIC_INDIC = "".join(chr(0x0660 + int(d)) for d in "0712345678")

PHONE_LURES = [
    "call 0712345678 now",
    "0712 345 678",
    "+254-712-345-678",
    "M-PESA REVERSAL " + FULL_WIDTH,
    "0712" + ZERO_WIDTH + "345678",
    EN_DASH.join(["0712", "345", "678"]),
    ARABIC_INDIC,
    7123456789,
]
LINK_LURES = [
    "pay at https://x.example/p",
    "www.example.co.ke",
    "refund at evil.com today",
    "bit.ly/abc",
    "HTTP://EVIL",
]


def body_ok(body: str, template: str | None = None, params: Mapping[str, object] | None = None) -> bool:
    """A safe message; a number from a vetted placeholder of `template` is passed over where it stands alone."""
    entry = CATALOGUE.get(template or "")
    vetted = [str(params[n]) for n in entry.limits if entry.kind(n).vetted] if entry and params else []
    spans = [(m.start(), m.end()) for v in vetted for m in re.finditer(re.escape(v), body)]
    return (
        gsm7_units(body) is not None
        and segments(body) <= MAX_SEGMENTS
        and not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in body)
        and lure(body, spans) is None
    )


def worded(template: str, **params: object) -> dict[str, object]:
    return {**TYPICAL[template], **params}


def far_past(template: str, filler: str) -> dict[str, object]:
    entry = CATALOGUE[template]
    return {n: filler * 1000 if isinstance(entry.kind(n), Text) else entry.kind(n).longest for n in entry.limits}


def test_every_template_in_the_catalogue_has_typical_params_and_pinned_wording():
    assert set(TYPICAL) == set(CATALOGUE) == set(EXPECTED), "a new entry needs its vector and its reviewed wording"


@pytest.mark.parametrize("template", sorted(CATALOGUE))
def test_each_entry_renders_its_reviewed_wording_as_one_gsm7_message(template):
    body = render(template, TYPICAL[template])
    assert body == EXPECTED[template]
    assert body_ok(body, template, TYPICAL[template])


@pytest.mark.parametrize("template", sorted(CATALOGUE))
@pytest.mark.parametrize("filler", ["x", "€", "word "])
def test_each_entry_fits_its_segment_cap_with_every_placeholder_far_past_its_limit(template, filler):
    long = far_past(template, filler)
    body = render(template, long)
    assert body_ok(body, template, long), "free text is cut to its limit in GSM-7 units, extension characters two"


BILLING_PARAMS = {"account", "amount_cents", "due_on", "paybill"}


def test_billing_notices_take_the_params_the_billing_spec_names():
    assert {t: set(e.limits) for t, e in CATALOGUE.items() if t.startswith("billing.")} == {
        "billing.invoice_issued": BILLING_PARAMS,
        "billing.invoice_due_soon": BILLING_PARAMS,
        "billing.invoice_due": BILLING_PARAMS,
        "billing.invoice_overdue": BILLING_PARAMS | {"pause_on"},
        "billing.features_paused": BILLING_PARAMS - {"due_on"},
    }, "docs/handoffs/specs/billing.md, section 9"


@pytest.mark.parametrize("template", [t for t in sorted(CATALOGUE) if t.startswith("billing.")])
def test_each_billing_notice_is_one_sms_even_at_the_largest_amount(template):
    entry = CATALOGUE[template]
    body = render(template, {n: entry.kind(n).longest for n in entry.limits})
    assert segments(body) == 1, "every owner gets these each month; a second segment doubles the bill"


def test_every_alert_kind_the_database_raises_and_every_install_notice_has_wording():
    sql = "\n".join(p.read_text(encoding="utf-8") for p in PROCS.rglob("*.sql"))
    kinds = set(re.findall(r"v_kind := '([a-z_.]+)'", sql)) | set(
        re.findall(r"raise_alert\(\s*[^,()]+,\s*'([a-z_.]+)'", sql)
    )
    install_sql = "\n".join(p.read_text(encoding="utf-8") for p in (PROCS / "install").rglob("*.sql"))
    notices = set(re.findall(r"'what', '([a-z_]+)'", install_sql))
    assert kinds and notices
    assert {f"alert.{k}" for k in kinds} | {f"install.{w}" for w in notices} <= set(CATALOGUE)


@pytest.mark.parametrize("template", ["alert.unheard_of", "", "ALERT.NO_PAYMENT", None, 7])
def test_a_template_with_no_wording_is_refused_never_guessed(template):
    with pytest.raises(RenderRefused) as e:
        render(template, {"title": "t", "body": "b"})  # type: ignore[arg-type]
    assert e.value.code == "template_unknown"


@pytest.mark.parametrize(
    ("value", "reason"),
    [(None, "missing"), (True, "not_text"), (1.5, "not_text"), ({"a": 1}, "not_text"), (["x"], "not_text")],
)
def test_a_placeholder_that_is_missing_or_not_text_is_refused_and_named(value, reason):
    with pytest.raises(RenderRefused) as e:
        render("install.vehicle_live", {"plate": value})
    assert (e.value.code, e.value.detail) == ("params_invalid", {"param": "plate", "reason": reason})


def test_an_absent_placeholder_and_params_that_are_not_an_object_are_refused():
    with pytest.raises(RenderRefused) as e:
        render("alert.no_payment", {"title": "KDA 123X"})
    assert e.value.detail == {"param": "body", "reason": "missing"}
    with pytest.raises(RenderRefused) as e:
        render("alert.no_payment", ["title", "body"])  # type: ignore[arg-type]
    assert e.value.detail == {"reason": "not_an_object"}


@pytest.mark.parametrize("value", ["", "   ", ZERO_WIDTH + BIDI_OVERRIDE, "\n\t"])
def test_a_placeholder_that_is_empty_once_cleaned_is_refused(value):
    with pytest.raises(RenderRefused) as e:
        render("install.vehicle_live", {"plate": value})
    assert e.value.detail == {"param": "plate", "reason": "empty"}


@pytest.mark.parametrize("value", PHONE_LURES)
def test_a_phone_number_in_a_param_is_refused_however_it_is_disguised(value):
    with pytest.raises(RenderRefused) as e:
        render("alert.no_payment", worded("alert.no_payment", body=value))
    assert e.value.detail == {"param": "body", "reason": "phone_shaped"}
    assert str(value) not in str(e.value) and str(value) not in str(e.value.detail)


@pytest.mark.parametrize("value", LINK_LURES)
def test_a_link_in_a_param_is_refused(value):
    with pytest.raises(RenderRefused) as e:
        render("alert.no_payment", worded("alert.no_payment", title=value))
    assert e.value.detail == {"param": "title", "reason": "link"}


def test_control_bidi_and_line_breaks_never_reach_the_message():
    hostile = "No fare" + BIDI_OVERRIDE + " paid" + chr(0x1B) + "[31m\r\nForged line" + chr(0)
    body = render("alert.no_payment", worded("alert.no_payment", body=hostile))
    assert body_ok(body) and "\n" not in body and "\r" not in body
    assert body.endswith(". No fare paid[31m Forged line")


def test_values_that_read_as_a_lure_only_once_joined_are_refused(monkeypatch):
    monkeypatch.setattr(
        templates, "CATALOGUE", {"x.joined": Template("Rada: {a}.{b} {c}{d}", dict.fromkeys("abcd", 9))}
    )
    with pytest.raises(RenderRefused) as e:
        render("x.joined", {"a": "evil", "b": "com", "c": "x", "d": "y"})
    assert e.value.detail == {"reason": "link"}
    with pytest.raises(RenderRefused) as e:
        render("x.joined", {"a": "a", "b": "b", "c": "0712", "d": "345678"})
    assert e.value.detail == {"reason": "phone_shaped"}


def test_a_value_ending_in_www_beside_a_full_stop_is_not_taken_for_a_link():
    assert render("install.vehicle_live", {"plate": "WWW"}).startswith("Rada: tracking is live on WWW. Open")


def test_a_param_is_filled_in_once_and_never_read_as_wording():
    body = render("alert.no_payment", worded("alert.no_payment", title="{body} {title.__class__} {0}"))
    assert body.startswith("Rada alert: {body} {title.__class__} {0}. No fare")


def test_typographic_punctuation_keeps_the_message_gsm7_and_anything_else_is_replaced():
    title = chr(0x201C) + "Kencom" + chr(0x201D) + " " + EN_DASH + " Ngara" + chr(0x2026) + " " + chr(0x1F68C)
    body = render("alert.no_payment", worded("alert.no_payment", title=title))
    assert body.startswith('Rada alert: "Kencom" - Ngara... ?. No fare')
    assert gsm7_units(body) is not None, "one UCS-2 character would make every segment 67 characters"


def test_a_value_ending_in_a_full_stop_does_not_get_a_second_one():
    body = render("alert.no_payment", worded("alert.no_payment", title="Ends with a stop."))
    assert "stop. No fare" in body and ".." not in body


def test_a_cut_value_keeps_its_ellipsis_without_a_fourth_dot():
    body = render("install.vehicle_live", {"plate": "KDA 123X and a very long tail"})
    assert "...." not in body and "... Open" in body


def test_a_long_value_is_cut_at_a_word_with_a_gsm7_ellipsis():
    body = render("alert.no_payment", worded("alert.no_payment", body="Fare " * 100))
    rendered = body.split(". ", 1)[1]
    assert rendered.endswith("Fare...") and gsm7_units(rendered) <= CATALOGUE["alert.no_payment"].limits["body"]


@pytest.mark.parametrize(
    "entry",
    [
        Template("Rada " + chr(0x2019) + " {a}", {"a": 10}),
        Template("Rada {a.b}", {"a.b": 10}),
        Template("Rada {a!r}", {"a": 10}),
        Template("Rada {a:>9}", {"a": 10}),
        Template("Rada {a}", {}),
        Template("Rada {a} {a}", {"a": 10}),
        Template("Rada {}", {"": 10}),
        Template("Rada: call 0712 345 678 about {a}", {"a": 10}),
        Template("Rada: see rada.example/{a}", {"a": 10}),
    ],
)
def test_the_catalogue_check_refuses_wording_that_is_not_gsm7_or_a_placeholder_that_is_not_a_bare_name(entry):
    with pytest.raises(ValueError):
        check_catalogue({"bad.entry": entry})


BILL = Template(
    "Rada: {amount} is due on {due}. Pay by M-Pesa to paybill {paybill}, account {account}.",
    {"amount": Money(), "due": Day(), "paybill": Digits(5, 7), "account": Digits(6, 6)},
)
BILL_PARAMS = {"amount": 1_250_000, "due": "2026-11-08", "paybill": "4123456", "account": "048215"}


@pytest.fixture
def billing(monkeypatch):
    monkeypatch.setattr(
        templates,
        "CATALOGUE",
        {"x.bill": BILL, "x.beside": Template("Rada: {route} {paybill}", {"route": 20, "paybill": Digits(5, 7)})},
    )


def test_typed_placeholders_write_the_amount_the_day_and_the_numbers_the_reader_types_back(billing):
    body = render("x.bill", BILL_PARAMS)
    assert body == "Rada: KSh 12,500 is due on 8 Nov. Pay by M-Pesa to paybill 4123456, account 048215."
    assert gsm7_units(body) is not None and segments(body) == 1
    assert lure(body) == "phone_shaped", "the seven-digit paybill passes only because its kind vetted it"


@pytest.mark.parametrize(
    ("route", "paybill", "detail"),
    [
        ("Route 12", "41234", {"reason": "phone_shaped"}),
        ("Route 1", "4123456", {"reason": "phone_shaped"}),
        ("x", "4123456 7", {"param": "paybill", "reason": "not_digits"}),
        ("x", "0712345678", {"param": "paybill", "reason": "not_digits"}),
    ],
)
def test_digits_that_run_into_a_vetted_number_or_a_number_too_long_for_it_are_refused(billing, route, paybill, detail):
    with pytest.raises(RenderRefused) as e:
        render("x.beside", {"route": route, "paybill": paybill})
    assert e.value.detail == detail
    assert paybill not in str(e.value) and paybill not in str(e.value.detail)


def test_a_typed_placeholder_with_no_value_is_refused_as_missing(billing):
    with pytest.raises(RenderRefused) as e:
        render("x.bill", {**BILL_PARAMS, "paybill": None})
    assert e.value.detail == {"param": "paybill", "reason": "missing"}


@pytest.mark.parametrize(
    ("cents", "text"),
    [
        (0, "KSh 0"),
        (5, "KSh 0.05"),
        (1_250_000, "KSh 12,500"),
        (1_250_050, "KSh 12,500.50"),
        (99_999_999_999, "KSh 999,999,999.99"),
    ],
)
def test_an_amount_in_cents_is_written_in_shillings_with_thousands_commas(cents, text):
    assert Money().fill("amount", cents) == text
    assert lure(text) is None


@pytest.mark.parametrize(
    ("kind", "raw", "reason"),
    [
        *[(Money(), raw, "not_an_amount") for raw in (-1, 100_000_000_000, True, 1.5, "12500", Decimal(1))],
        *[
            (Day(), raw, "not_a_date")
            for raw in (
                "2026-02-30",
                "20261108",
                "2026-W45-1",
                "2026-11-08T00:00",
                " 2026-11-08",
                "8 Nov",
                "".join(chr(0xFF10 + int(d)) if d.isdigit() else d for d in "2026-11-08"),
                20261108,
                date(2026, 11, 8),
            )
        ],
        *[
            (Digits(5, 7), raw, "not_digits")
            for raw in ("0712345678", "1234", "412 345", "+254712", "41234a", " 41234", "", FULL_WIDTH[:6], 412345)
        ],
        (Digits(6, 6), ARABIC_INDIC[:6], "not_digits"),
    ],
)
def test_a_typed_value_outside_its_grammar_is_refused_and_named(kind, raw, reason):
    with pytest.raises(RenderRefused) as e:
        kind.fill("p", raw)
    assert (e.value.code, e.value.detail) == ("params_invalid", {"param": "p", "reason": reason})


@pytest.mark.parametrize(("iso", "text"), [("2026-11-08", "8 Nov"), ("2027-01-31", "31 Jan"), ("2028-02-29", "29 Feb")])
def test_a_day_is_written_as_day_and_month_whatever_the_locale(iso, text):
    assert Day().fill("due", iso) == text


@pytest.mark.parametrize(("fewest", "most"), [(5, 8), (0, 3), (6, 5)])
def test_a_digits_kind_never_spans_more_than_seven_digits(fewest, most):
    with pytest.raises(ValueError):
        Digits(fewest, most)


@pytest.mark.parametrize(
    "entry",
    [
        Template("Rada: pay {paybill} {account}", {"paybill": Digits(5, 7), "account": Digits(6, 6)}),
        Template("Rada: {note} {amount}", {"note": 290, "amount": Money()}),
        Template("Rada: {a}.{b}", {"a": 9, "b": 9}),
    ],
)
def test_the_catalogue_check_refuses_an_entry_that_fails_with_every_placeholder_at_its_longest(entry):
    with pytest.raises(ValueError):
        check_catalogue({"bad.entry": entry})
    check_catalogue({"ok.entry": BILL})


@settings(max_examples=200, deadline=None)
@given(cents=st.integers(0, 99_999_999_999), day=st.dates())
def test_any_amount_and_any_day_are_written_without_reading_as_a_phone_number(cents, day):
    for text in (Money().fill("amount", cents), Day().fill("due", day.isoformat())):
        assert lure(text) is None and gsm7_units(text) is not None


hostile_value = st.one_of(
    st.text(max_size=600),
    st.text(alphabet=st.characters(categories=["Cc", "Cf", "Zs", "Zl", "Nd", "Pd", "Pi", "Pf"]), max_size=200),
    st.sampled_from([*PHONE_LURES, *LINK_LURES, "{title}", "€" * 300, "www", "1234567"]),
    st.integers(),
    st.none(),
    st.booleans(),
    st.floats(),
)


TYPED_VALUES = {
    Digits: st.text(alphabet="0123456789", max_size=9),
    Money: st.integers(-10, 10**12),
    Day: st.dates().map(date.isoformat),
}


@settings(max_examples=300, deadline=None)
@given(template=st.sampled_from(sorted(CATALOGUE)), data=st.data())
def test_hostile_params_give_a_safe_message_or_a_typed_refusal_never_anything_else(template, data):
    entry = CATALOGUE[template]
    params = {
        name: data.draw(
            hostile_value
            if isinstance(entry.kind(name), Text)
            else st.one_of(hostile_value, TYPED_VALUES[type(entry.kind(name))]),
            label=name,
        )
        for name in entry.limits
    }
    try:
        body = render(template, params)
    except RenderRefused as e:
        assert e.code == "params_invalid" and set(e.detail) <= {"param", "reason"}
    else:
        assert body_ok(body, template, params)
