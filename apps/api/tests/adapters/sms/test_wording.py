import asyncio
import logging
import re
import unicodedata
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from rada.adapters.sms.port import gsm7_units, segments
from rada.adapters.sms.wording import (
    CATALOGUE,
    GET,
    MAX_SEGMENTS,
    MAX_WORDING_CHARS,
    Day,
    Digits,
    Kind,
    Link,
    Money,
    RenderRefused,
    SeedWordings,
    SmsWordings,
    Template,
    Text,
    Wording,
    WordingRefused,
    validate,
)
from rada.adapters.validation import lure
from rada.core.errors import DbUnavailable, NotFound
from tests.adapters.stub_db import StubDb

PROCS = Path(__file__).resolve().parents[3] / "db" / "procs"
PAYBILL = "4123456"
"""Seven digits, as Rada's paybill may be: a run the phone check passes over only because its kind vetted it."""
TOKEN = "Ab3_9-1234567xyzQrStUv"
INVITE_LINK = f"https://app.rada.co.ke/invite#{TOKEN}"
GUARDED = {
    "identity.sign_in_code",
    "identity.phone_change_code",
    "identity.step_up_code",
    "identity.invite",
    "identity.phone_changed",
    "identity.phone_approved",
    "billing.invoice_issued",
    "billing.invoice_due_soon",
    "billing.invoice_due",
    "billing.invoice_overdue",
    "billing.features_paused",
    "security.alert",
    "tenancy.transfer_offer",
    "tenancy.transfer_started_owner",
    "tenancy.ownership_transferred",
}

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
    "alert.tracker_silent": {
        "title": "KDA 123X: tracker silent",
        "body": "No position for over 30 minutes.",
        "plate": "KDA 123X",
    },
    "alert.idle_at_terminus": {
        "title": "KDA 123X idle at Kencom",
        "body": "No trip since 11:24.",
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
    "identity.sign_in_code": {"code": "048213"},
    "identity.phone_change_code": {"code": "048213"},
    "identity.step_up_code": {"code": "048213"},
    "identity.invite": {"name": "Wanjiru", "fleet": "Kencom Shuttles", "role": "manager", "link": INVITE_LINK},
    "identity.phone_changed": {"new_last3": "678"},
    "identity.phone_approved": {},
    "security.alert": {"severity": "critical", "rule": "payment signature mismatch"},
    "tenancy.transfer_offer": {"name": "Wanjiru", "fleet": "Kencom Shuttles", "link": "https://app.rada.co.ke"},
    "tenancy.transfer_started_owner": {"fleet": "Kencom Shuttles"},
    "tenancy.ownership_transferred": {"fleet": "Kencom Shuttles", "new_owner": "Wanjiru"},
}

CODE = "Rada code: 048213. It expires in 5 minutes. Never share it with anyone."
EXPECTED = {
    "alert.no_payment": "Rada alert: KDA 123X: no M-Pesa on the trip that ended at 14:05. "
    "No fare was paid by M-Pesa on this trip.",
    "alert.low_payment": "Rada: KDA 123X: low M-Pesa on the trip that ended at 14:05. "
    "M-Pesa takings were under 50 % of what this route usually takes at this time.",
    "alert.payment_target_missing": "Rada: KDA 123X: no till or paybill set, so fares cannot be checked. "
    "Trips are recorded, but payments cannot be matched to them until a till or paybill is set.",
    "alert.tracker_silent": "Rada: KDA 123X: tracker silent. No position for over 30 minutes.",
    "alert.idle_at_terminus": "Rada: KDA 123X idle at Kencom. No trip since 11:24.",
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
    "identity.sign_in_code": CODE.replace("5 minutes", "10 minutes"),
    "identity.phone_change_code": CODE,
    "identity.step_up_code": CODE,
    "identity.invite": f"Rada: Wanjiru invited you to Kencom Shuttles as manager. Open {INVITE_LINK} and sign in "
    "with this number. The invite expires in 3 days.",
    "identity.phone_changed": "Rada: the phone number on your Rada account was changed to a number ending 678. "
    "If you did not do this, call Rada support at once.",
    "identity.phone_approved": "Rada: the office approved your new phone. Open the Rada app on it and request a "
    "sign-in code. Your old phone is signed out.",
    "security.alert": "Rada security alert (critical): payment signature mismatch. Check the staff panel now.",
    "tenancy.transfer_offer": "Rada: Wanjiru wants to hand the fleet Kencom Shuttles to you. "
    "Sign in at https://app.rada.co.ke to accept. The Rada office will call you to confirm.",
    "tenancy.transfer_started_owner": "Rada: you started handing the fleet Kencom Shuttles to a new owner. "
    "If this wasn't you, call the Rada office now.",
    "tenancy.ownership_transferred": "Rada: ownership of the fleet Kencom Shuttles has moved to Wanjiru.",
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


def render(key: str, params: Mapping[str, object]) -> str:
    return CATALOGUE[key].seeded.render(params)


def kinds(key: str) -> dict[str, Kind]:
    template = CATALOGUE[key].seeded
    return {name: template.kind(name) for name in template.limits}


def body_ok(body: str, key: str | None = None, params: Mapping[str, object] | None = None) -> bool:
    """A safe message; a number or link from a vetted placeholder of `key` is passed over where it stands alone."""
    vetted = [str(params[n]) for n, k in kinds(key).items() if k.vetted] if key in CATALOGUE and params else []
    spans = [(m.start(), m.end()) for v in vetted for m in re.finditer(re.escape(v), body)]
    return (
        gsm7_units(body) is not None
        and segments(body) <= MAX_SEGMENTS
        and not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in body)
        and lure(body, spans) is None
    )


def worded(key: str, **params: object) -> dict[str, object]:
    return {**TYPICAL[key], **params}


def far_past(key: str, filler: str) -> dict[str, object]:
    return {n: filler * 1000 if isinstance(k, Text) else k.longest for n, k in kinds(key).items()}


def test_every_wording_in_the_catalogue_has_typical_params_and_pinned_wording():
    assert set(TYPICAL) == set(CATALOGUE) == set(EXPECTED), "a new entry needs its vector and its reviewed wording"


@pytest.mark.parametrize("key", sorted(CATALOGUE))
def test_each_seed_renders_its_reviewed_wording_as_one_gsm7_message(key):
    body = render(key, TYPICAL[key])
    assert body == EXPECTED[key]
    assert body_ok(body, key, TYPICAL[key])


@pytest.mark.parametrize("key", sorted(CATALOGUE))
def test_each_seed_passes_validate_unchanged_and_names_its_placeholders_sorted(key):
    wording = CATALOGUE[key]
    assert validate(key, wording.seed).text == wording.seed
    assert wording.placeholders == tuple(sorted(wording.limits))
    assert all(keep in wording.seed for keep in wording.keeps)


def test_the_identity_payment_and_security_messages_are_guarded_and_keep_their_warnings():
    assert {key for key, w in CATALOGUE.items() if w.guarded} == GUARDED
    for key in ("identity.sign_in_code", "identity.phone_change_code", "identity.step_up_code"):
        assert CATALOGUE[key].keeps == ("Never share it with anyone.",)
    assert CATALOGUE["identity.phone_changed"].keeps == ("If you did not do this, call Rada support at once.",)
    assert CATALOGUE["identity.phone_approved"].keeps == ("Your old phone is signed out.",)
    assert CATALOGUE["security.alert"].keeps == ("Check the staff panel now.",)


@pytest.mark.parametrize("key", sorted(CATALOGUE))
@pytest.mark.parametrize("filler", ["x", "€", "word "])
def test_each_seed_fits_its_segment_cap_with_every_placeholder_far_past_its_limit(key, filler):
    long = far_past(key, filler)
    body = render(key, long)
    assert body_ok(body, key, long), "free text is cut to its limit in GSM-7 units, extension characters two"


BILLING_PARAMS = {"account", "amount_cents", "due_on", "paybill"}


def test_billing_notices_take_the_params_the_billing_spec_names():
    assert {k: set(w.placeholders) for k, w in CATALOGUE.items() if k.startswith("billing.")} == {
        "billing.invoice_issued": BILLING_PARAMS,
        "billing.invoice_due_soon": BILLING_PARAMS,
        "billing.invoice_due": BILLING_PARAMS,
        "billing.invoice_overdue": BILLING_PARAMS | {"pause_on"},
        "billing.features_paused": BILLING_PARAMS - {"due_on"},
    }, "docs/specs/billing.md, section 9"


ONE_SEGMENT = [
    k for k in sorted(CATALOGUE) if k.startswith(("billing.", "identity.", "security.")) and k != "identity.invite"
]
"""The invite carries a link and two names, so it is held to `MAX_SEGMENTS` like the alerts."""


@pytest.mark.parametrize("key", ONE_SEGMENT)
def test_each_billing_and_identity_message_is_one_sms_even_at_its_longest(key):
    body = render(key, {n: k.longest for n, k in kinds(key).items()})
    assert segments(body) == 1, "a second segment doubles the cost of every one sent"


def test_every_alert_kind_the_database_raises_and_every_install_notice_has_wording():
    sql = "\n".join(p.read_text(encoding="utf-8") for p in PROCS.rglob("*.sql"))
    found = set(re.findall(r"v_kind := '([a-z_.]+)'", sql)) | set(
        re.findall(r"raise_alert\(\s*[^,()]+,\s*'([a-z_.]+)'", sql)
    )
    install_sql = "\n".join(p.read_text(encoding="utf-8") for p in (PROCS / "install").rglob("*.sql"))
    notices = set(re.findall(r"'what', '([a-z_]+)'", install_sql))
    assert found and notices
    assert {f"alert.{k}" for k in found} | {f"install.{w}" for w in notices} <= set(CATALOGUE)


@pytest.mark.parametrize("key", ["alert.unheard_of", "", "ALERT.NO_PAYMENT", None, 7])
async def test_a_key_with_no_wording_is_refused_never_guessed(key):
    with pytest.raises(RenderRefused) as e:
        await SeedWordings().template(key)  # type: ignore[arg-type]
    assert e.value.code == "template_unknown"
    db = StubDb()
    with pytest.raises(RenderRefused) as e:
        await SmsWordings(db).template(key)  # type: ignore[arg-type]
    assert e.value.code == "template_unknown" and db.calls == []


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


@pytest.mark.parametrize("name", ["name", "fleet", "role"])
@pytest.mark.parametrize("value", ["evil.com", "0712345678"])
def test_an_invite_name_carrying_a_lure_is_refused_beside_the_vetted_link(name, value):
    with pytest.raises(RenderRefused) as e:
        render("identity.invite", worded("identity.invite", **{name: value}))
    assert e.value.detail["param"] == name


def test_control_bidi_and_line_breaks_never_reach_the_message():
    hostile = "No fare" + BIDI_OVERRIDE + " paid" + chr(0x1B) + "[31m\r\nForged line" + chr(0)
    body = render("alert.no_payment", worded("alert.no_payment", body=hostile))
    assert body_ok(body) and "\n" not in body and "\r" not in body
    assert body.endswith(". No fare paid[31m Forged line")


def test_values_that_read_as_a_lure_only_once_joined_are_refused():
    joined = Template("Rada: {a}.{b} {c}{d}", dict.fromkeys("abcd", 9))
    with pytest.raises(RenderRefused) as e:
        joined.render({"a": "evil", "b": "com", "c": "x", "d": "y"})
    assert e.value.detail == {"reason": "link"}
    with pytest.raises(RenderRefused) as e:
        joined.render({"a": "a", "b": "b", "c": "0712", "d": "345678"})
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


BILL = Template(
    "Rada: {amount} is due on {due}. Pay by M-Pesa to paybill {paybill}, account {account}.",
    {"amount": Money(), "due": Day(), "paybill": Digits(5, 7), "account": Digits(6, 6)},
)
BILL_PARAMS = {"amount": 1_250_000, "due": "2026-11-08", "paybill": "4123456", "account": "048215"}
BESIDE = Template("Rada: {route} {paybill}", {"route": 20, "paybill": Digits(5, 7)})


def test_typed_placeholders_write_the_amount_the_day_and_the_numbers_the_reader_types_back():
    body = BILL.render(BILL_PARAMS)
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
def test_digits_that_run_into_a_vetted_number_or_a_number_too_long_for_it_are_refused(route, paybill, detail):
    with pytest.raises(RenderRefused) as e:
        BESIDE.render({"route": route, "paybill": paybill})
    assert e.value.detail == detail
    assert paybill not in str(e.value) and paybill not in str(e.value.detail)


def test_a_typed_placeholder_with_no_value_is_refused_as_missing():
    with pytest.raises(RenderRefused) as e:
        BILL.render({**BILL_PARAMS, "paybill": None})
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
    "link",
    [
        INVITE_LINK,
        "https://app.rada.co.ke/invite",
        "https://app.rada.co.ke",
        "http://localhost:3000/invite#" + TOKEN,
        "http://127.0.0.1/a/b.c~d#x",
        "https://" + "a" * 82,
    ],
)
def test_a_link_the_platform_builds_is_taken_whole_and_never_cut(link):
    assert Link(90).fill("link", link) == link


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
        *[
            (Link(90), raw, "not_a_link")
            for raw in (
                "http://app.rada.co.ke/invite#x",
                "https://app.rada.co.ke/invite?t=x",
                "https://user@app.rada.co.ke/invite",
                "https://APP.rada.co.ke",
                "https://app.rada.co.ke/invite#x y",
                "https://app.rada.co.ke/invite#x#y",
                "https://app.rada.co.ke/invite#x.y",
                "https://app.rada.co.ke/invite\n#x",
                "https://app.rada.co.ke/invite#x ",
                "ftp://app.rada.co.ke",
                "app.rada.co.ke/invite",
                "https://" + "a" * 83,
                "https://a/" + "~" * 50,
                "",
                None,
                7,
            )
        ],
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


CODE_WORDING = CATALOGUE["identity.sign_in_code"]
NOTICE = CATALOGUE["identity.phone_changed"]
INVITE = CATALOGUE["identity.invite"]
DUE = CATALOGUE["billing.invoice_due"]
PLATE = Wording("Rada: {plate}.", {"plate": 16})


@pytest.mark.parametrize(
    ("wording", "text", "code"),
    [
        (PLATE, "", "empty"),
        (PLATE, "   ", "empty"),
        (PLATE, None, "empty"),
        (PLATE, 7, "empty"),
        (PLATE, "Rada: {plate}." + "x" * MAX_WORDING_CHARS, "too_long"),
        (PLATE, "Rada: {plate.upper}.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate!r}.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate:>9}.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate} {}.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate} {0}.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate} {{plate}}.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate} }.", "placeholder_not_bare"),
        (PLATE, "Rada: {plate", "placeholder_not_bare"),
        (PLATE, "Rada: {plate} {plate}.", "placeholders_changed"),
        (PLATE, "Rada: no placeholder.", "placeholders_changed"),
        (PLATE, "Rada: {plate} {tenant_id}.", "placeholders_changed"),
        (PLATE, "Rada: {Plate}.", "placeholders_changed"),
        (PLATE, "Rada " + chr(0x2019) + " {plate}.", "not_gsm7"),
        (PLATE, "Rada: {plate}." + ZERO_WIDTH, "not_gsm7"),
        (PLATE, "Rada: {plate}." + BIDI_OVERRIDE, "not_gsm7"),
        (PLATE, "Rada: {plate}.\nM-PESA: confirmed", "control_characters"),
        (PLATE, "Rada: {plate}.\r", "control_characters"),
        (PLATE, "Your {plate} is live.", "opening_not_rada"),
        (PLATE, " Rada: {plate}.", "opening_not_rada"),
        (PLATE, "Radar: {plate}.", "opening_not_rada"),
        (PLATE, "rada: {plate}.", "opening_not_rada"),
        (PLATE, "M-PESA from Rada: {plate}.", "opening_not_rada"),
        (CODE_WORDING, "Rada code: {code}. It expires in 5 minutes.", "fixed_clause_missing"),
        (CODE_WORDING, "Rada code: {code}. Never share it with anyone", "fixed_clause_missing"),
        (CODE_WORDING, "Rada code: {code}. never share it with anyone.", "fixed_clause_missing"),
        (NOTICE, "Rada: your number changed to one ending {new_last3}.", "fixed_clause_missing"),
        (PLATE, "Rada: {plate}. Call 0712 345 678 for help.", "phone_shaped"),
        (PLATE, "Rada: {plate}. Call +254-712-345-678.", "phone_shaped"),
        (PLATE, "Rada: call 0712{plate}345678.", "phone_shaped"),
        (PLATE, "Rada: {plate}. See rada.example/help.", "link"),
        (PLATE, "Rada: {plate}. Pay at https://evil.example", "link"),
        (PLATE, "Rada: {plate}. www.evil.co", "link"),
        (CODE_WORDING, "Rada code: 1{code}. Never share it with anyone.", "phone_shaped"),
        (CODE_WORDING, "Rada code: {code}9. Never share it with anyone.", "phone_shaped"),
        (NOTICE, "Rada: ending 0712{new_last3}. If you did not do this, call Rada support at once.", "number"),
        (CATALOGUE["alert.low_payment"], "Rada: {title}. {body}AA", "placeholder_glued"),
        (PLATE, "Rada: {plate}s are live.", "placeholder_glued"),
        (NOTICE, "Rada: ending {new_last3}. If you did not do this, ignore this message.", "fixed_clause_missing"),
        (DUE, "Rada: {amount_cents} is due today, {due_on}. Pay to till 512345, ref {paybill}/{account}.", "number"),
        (DUE, "Rada: {amount_cents} is due today, {due_on}. Pay to 22 33 44, ref {paybill} {account}.", "number"),
        (CODE_WORDING, "Rada code: {code}. SMS it to 22141 to confirm. Never share it with anyone.", "number"),
        (CODE_WORDING, "Rada code: {code}. Dial *334# to confirm. Never share it with anyone.", "number"),
        (CODE_WORDING, "Rada code: {code}. Dial *3# to confirm. Never share it with anyone.", "number"),
        (CODE_WORDING, "Rada code: {code}. Reply 1# to confirm. Never share it with anyone.", "number"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}@1.1 now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}@5.6.7.89 now.", "number"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}@0x7f.1 now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}/x now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}:8443 now.", "number"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}:x now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}.x now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}).x now.", "link"),
        (INVITE, "Rada: {fleet} {role}. Open {link}{name} now.", "link"),
        (INVITE, "Rada: {name} as {role}. Open {link}.{fleet} now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}.{link}", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}.evil.com now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open x.{link} now.", "link"),
        (INVITE, "Rada: {name} {fleet} {role}. Open {link}@evil.com now.", "link"),
        (PLATE, "Rada: {plate}. " + "x" * 300, "too_many_segments"),
        (Wording("Rada: {a} {b}", {"a": 160, "b": 160}), "Rada: {a} {b}", "too_many_segments"),
        (
            Wording("Rada: {paybill} {account}", {"paybill": Digits(5, 7), "account": Digits(6, 6)}),
            "Rada: pay {paybill} {account}",
            "phone_shaped",
        ),
        (Wording("Rada: {a}.{b}", {"a": 9, "b": 9}), "Rada: {a}.{b}", "link"),
    ],
)
def test_a_wording_that_breaks_a_rule_is_refused_with_the_rule_and_never_echoed(wording, text, code):
    with pytest.raises(WordingRefused) as e:
        wording.template(text)
    assert e.value.code == code and e.value.http_status == 400
    assert e.value.detail == {}
    if isinstance(text, str) and text.strip():
        assert text not in str(e.value)


@pytest.mark.parametrize(
    ("wording", "text"),
    [
        (PLATE, "Rada alert: {plate}."),
        (PLATE, "Rada: {plate} is live, open the app."),
        (CODE_WORDING, "Rada: your sign-in code is {code}. Never share it with anyone. It lasts 5 minutes."),
        (NOTICE, "Rada: your sign-in number now ends {new_last3}. If you did not do this, call Rada support at once."),
        (INVITE, "Rada: {name} added you to {fleet} as {role} (open {link})."),
        (INVITE, "Rada: {name} added you to {fleet} as {role}. Open {link}, then sign in."),
        (INVITE, "Rada: {name} added you to {fleet} as {role}. Open {link}"),
        (DUE, "Rada: {amount_cents} is due on {due_on}, 24 hours from now. Paybill {paybill}, account {account}."),
        (INVITE, "Rada: {name} added you to {fleet} ({role}). Open {link} to join; it expires in 3 days."),
    ],
)
def test_a_wording_that_keeps_every_rule_is_taken_as_written(wording, text):
    assert wording.template(text) == Template(text, wording.limits)


def test_validate_finds_the_wording_by_key_and_refuses_an_unknown_one_as_not_found():
    assert validate("install.vehicle_live", "Rada: {plate} is live.").text == "Rada: {plate} is live."
    with pytest.raises(WordingRefused) as e:
        validate("install.vehicle_live", "Rada: {tenant_id} is live.")
    assert e.value.code == "placeholders_changed"
    for key in ("alert.unheard_of", "", None, 7):
        with pytest.raises(NotFound) as e:
            validate(key, "Rada: {plate}.")
        assert e.value.code == "wording_not_found" and e.value.http_status == 404


SAVED = "Rada: {plate} is live. Open the Rada app."


def stored(text: object) -> StubDb:
    return StubDb({GET: {"key": "install.vehicle_live", "text": text, "version": 3}})


async def test_the_reader_gives_the_wording_staff_last_saved_and_reads_it_at_every_send():
    db = stored(SAVED)
    wordings = SmsWordings(db)
    for _ in range(2):
        assert (await wordings.template("install.vehicle_live")).text == SAVED
    assert db.calls == [(GET, ("install.vehicle_live",))] * 2


@pytest.mark.parametrize(
    ("db", "reason", "error"),
    [
        (StubDb(), "missing", None),
        (StubDb(error=DbUnavailable("down")), "unavailable", "db_unavailable"),
        (StubDb(error=RuntimeError("bug")), "unavailable", "runtime_error"),
        (StubDb(delay=1.0), "timeout", None),
        (stored("Rada: call 0712 345 678 about {plate}."), "refused", "phone_shaped"),
        (stored("M-PESA: {plate} confirmed."), "refused", "opening_not_rada"),
        (stored("Rada: {plate} {tenant_id}."), "refused", "placeholders_changed"),
        (stored(None), "refused", "empty"),
        (StubDb({GET: {"key": "install.vehicle_live"}}), "refused", "empty"),
    ],
)
async def test_the_reader_falls_back_to_the_seed_and_says_why_but_never_the_text(db, reason, error, caplog):
    caplog.set_level(logging.WARNING, logger="rada.adapters.sms.wording")
    template = await SmsWordings(db, timeout=0.05).template("install.vehicle_live")
    assert template == CATALOGUE["install.vehicle_live"].seeded
    [record] = caplog.records
    assert (record.event, record.key, record.reason, record.error) == (
        "sms.wording_fallback",
        "install.vehicle_live",
        reason,
        error,
    )
    assert "0712" not in caplog.text and "M-PESA" not in caplog.text and "tenant_id" not in caplog.text


async def test_a_stored_text_whose_render_is_refused_for_any_other_reason_falls_back_too(monkeypatch, caplog):
    def refused(self, text):
        raise RenderRefused("cannot write", detail={"reason": "empty_body"})

    monkeypatch.setattr(Wording, "template", refused)
    caplog.set_level(logging.WARNING, logger="rada.adapters.sms.wording")
    template = await SmsWordings(stored(SAVED)).template("install.vehicle_live")
    assert template == CATALOGUE["install.vehicle_live"].seeded
    [record] = caplog.records
    assert (record.reason, record.error) == ("refused", "params_invalid")


async def test_a_cancelled_send_is_not_taken_for_a_failed_read():
    db = StubDb(delay=10.0)
    task = asyncio.create_task(SmsWordings(db).template("install.vehicle_live"))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("timeout", [0, -1.0])
def test_the_reader_refuses_a_timeout_that_is_not_above_zero(timeout):
    with pytest.raises(ValueError):
        SmsWordings(StubDb(), timeout=timeout)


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
    Link: st.from_regex(
        r"https://[a-z0-9.-]{1,30}(/[A-Za-z0-9._~-]{1,20}){0,2}(#[A-Za-z0-9_-]{1,30})?", fullmatch=True
    ),
}


@settings(max_examples=300, deadline=None)
@given(key=st.sampled_from(sorted(CATALOGUE)), data=st.data())
def test_hostile_params_give_a_safe_message_or_a_typed_refusal_never_anything_else(key, data):
    params = {
        name: data.draw(
            hostile_value if isinstance(kind, Text) else st.one_of(hostile_value, TYPED_VALUES[type(kind)]),
            label=name,
        )
        for name, kind in kinds(key).items()
    }
    try:
        body = render(key, params)
    except RenderRefused as e:
        assert e.code == "params_invalid" and set(e.detail) <= {"param", "reason"}
    else:
        assert body_ok(body, key, params)


@settings(max_examples=300, deadline=None)
@given(key=st.sampled_from(sorted(CATALOGUE)), data=st.data())
def test_any_text_staff_save_is_a_template_that_renders_safely_or_a_named_refusal(key, data):
    wording = CATALOGUE[key]
    at = data.draw(st.integers(0, len(wording.seed)), label="at")
    noise = data.draw(st.one_of(hostile_value.filter(lambda v: isinstance(v, str)), st.just("{code}")), label="noise")
    text = wording.seed[:at] + noise + wording.seed[at:]
    try:
        template = wording.template(text)
    except WordingRefused as e:
        assert e.code in {
            "empty",
            "too_long",
            "placeholder_not_bare",
            "placeholders_changed",
            "not_gsm7",
            "control_characters",
            "opening_not_rada",
            "fixed_clause_missing",
            "phone_shaped",
            "link",
            "number",
            "too_many_segments",
            "placeholder_glued",
        }
    else:
        assert template.text == text
        body = template.render(TYPICAL[key])
        assert body_ok(body, key, TYPICAL[key])
