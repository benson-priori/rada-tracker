"""SMS wording for every notification template, and the one function that fills it in.

The catalogue is the place to review and change wording. Each entry is the text, with `{name}` placeholders, and
each placeholder's limit: the most GSM-7 units of free text it may take, or a typed kind (`Digits`, `Money`,
`Day`) whose grammar bounds it. The wording is the user's approved text; change it only with their sign-off. An
alert's own sentence (its title and body) is written by the rule that raised it, in SQL, so the alert list and the
SMS say the same thing.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from string import Formatter
from typing import ClassVar, Protocol

from rada.adapters.sms.port import SmsPermanent, gsm7_units, validate_body
from rada.adapters.validation import lure, one_line
from rada.core.errors import Invalid

MAX_SEGMENTS = 2
"""One notice costs at most two SMS: `check_catalogue` renders every entry with each placeholder at its longest."""
MAX_PARAM_CHARS = 4096
"""The database refuses params over 4 KiB; a larger value is cut before any work is done on it."""


class Kind(Protocol):
    """How one placeholder's value is checked and written. `fill` gives the text or raises `RenderRefused` naming
    the placeholder; `longest` is the widest value it accepts. A `vetted` kind's text has passed its own stricter
    grammar, so the message's phone check passes over it, though not over digits run into it."""

    vetted: ClassVar[bool]

    @property
    def longest(self) -> object: ...

    def fill(self, name: str, raw: object) -> str: ...


@dataclass(frozen=True)
class Template:
    text: str
    limits: Mapping[str, "int | Kind"]

    def kind(self, name: str) -> Kind:
        """The placeholder's kind; a bare number is free text of at most that many GSM-7 units."""
        limit = self.limits[name]
        return Text(limit) if isinstance(limit, int) else limit


@dataclass(frozen=True)
class Text:
    """Outside text in one line, cut at a word to `limit` GSM-7 units, refused if it carries a phone number or a
    link. Anything not GSM-7 becomes `?`."""

    limit: int
    vetted: ClassVar[bool] = False

    @property
    def longest(self) -> str:
        return "x" * self.limit

    def fill(self, name: str, raw: object) -> str:
        if isinstance(raw, bool) or not isinstance(raw, str | int):
            raise _refused(name, "not_text")
        text = one_line(str(raw)[:MAX_PARAM_CHARS].translate(_GSM7_FORMS))
        reason = lure(text)
        text = _cut("".join(ch if gsm7_units(ch) is not None else "?" for ch in text), self.limit)
        reason = reason or lure(text)
        if reason:
            raise RenderRefused("a placeholder carries a lure", detail={"param": name, "reason": reason})
        if not text:
            raise _refused(name, "empty")
        return text


@dataclass(frozen=True)
class Digits:
    """A number the reader types back, such as a paybill or an account number: `fewest` to `most` ASCII digits,
    given as text so a leading zero survives, never cut. Seven digits at most, shorter than a Kenyan mobile number,
    which is why the phone check passes over it; only values from the platform's own records belong here."""

    fewest: int
    most: int
    vetted: ClassVar[bool] = True

    def __post_init__(self) -> None:
        if not 1 <= self.fewest <= self.most <= 7:
            raise ValueError("Digits takes 1 <= fewest <= most <= 7")

    @property
    def longest(self) -> str:
        return "9" * self.most

    def fill(self, name: str, raw: object) -> str:
        if isinstance(raw, str) and raw.isascii() and raw.isdigit() and self.fewest <= len(raw) <= self.most:
            return raw
        raise _refused(name, "not_digits")


@dataclass(frozen=True)
class Money:
    """Whole cents as an integer, written in shillings with thousands commas: `KSh 12,500`, or `KSh 12,500.50`
    when there are cents. The commas keep any amount from reading as a phone number."""

    most: int = 99_999_999_999
    vetted: ClassVar[bool] = False

    @property
    def longest(self) -> int:
        return self.most

    def fill(self, name: str, raw: object) -> str:
        if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= self.most:
            raise _refused(name, "not_an_amount")
        shillings, cents = divmod(raw, 100)
        return f"KSh {shillings:,}" + (f".{cents:02d}" if cents else "")


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


@dataclass(frozen=True)
class Day:
    """A calendar date given as ISO `YYYY-MM-DD`, written `8 Nov` with no year: a date in digits reads as a phone
    number, and the month's name is fixed here, never the process locale's."""

    vetted: ClassVar[bool] = False

    @property
    def longest(self) -> str:
        return "2026-11-28"

    def fill(self, name: str, raw: object) -> str:
        try:
            day = date.fromisoformat(raw) if isinstance(raw, str) and _ISO_DATE.fullmatch(raw) else None
        except ValueError:
            day = None
        if day is None:
            raise _refused(name, "not_a_date")
        return f"{day.day} {_MONTHS[day.month - 1]}"


_BILL = {"account": Digits(6, 6), "amount_cents": Money(), "due_on": Day(), "paybill": Digits(5, 7)}
_PAY = " Pay by M-Pesa to paybill {paybill}, account {account}."

CATALOGUE: Mapping[str, Template] = {
    "alert.no_payment": Template("Rada alert: {title}. {body}", {"title": 120, "body": 160}),
    "alert.low_payment": Template("Rada: {title}. {body}", {"title": 120, "body": 160}),
    "alert.payment_target_missing": Template("Rada: {title}. {body}", {"title": 120, "body": 160}),
    "install.vehicle_live": Template(
        "Rada: tracking is live on {plate}. Open the Rada app to see it on the map.", {"plate": 16}
    ),
    "billing.invoice_issued": Template("Rada: your invoice of {amount_cents} is ready, due on {due_on}." + _PAY, _BILL),
    "billing.invoice_due_soon": Template("Rada reminder: {amount_cents} is due on {due_on}." + _PAY, _BILL),
    "billing.invoice_due": Template("Rada: {amount_cents} is due today, {due_on}." + _PAY, _BILL),
    "billing.invoice_overdue": Template(
        "Rada: {amount_cents} is due now, unpaid since {due_on}." + _PAY + " Features drop to Basic on {pause_on}.",
        {**_BILL, "pause_on": Day()},
    ),
    "billing.features_paused": Template(
        "Rada: your account is on Basic features until {amount_cents} is paid." + _PAY,
        {name: kind for name, kind in _BILL.items() if name != "due_on"},
    ),
}

ELLIPSIS = "..."
_SINGLE_QUOTES = (0x2018, 0x2019, 0x201A, 0x201B)
_DOUBLE_QUOTES = (0x201C, 0x201D, 0x201E)
_DASHES = (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212)
_GSM7_FORMS = str.maketrans(
    {chr(c): "'" for c in _SINGLE_QUOTES} | {chr(c): '"' for c in _DOUBLE_QUOTES} | {chr(c): "-" for c in _DASHES}
)
"""Typographic quotes and dashes have GSM-7 twins; one left in would turn the whole message into UCS-2."""


class RenderRefused(Invalid):
    """The notice cannot be written: `template_unknown`, or `params_invalid` with `detail` naming the placeholder
    and the reason. Never carries a param's value, which may be the very text being refused."""

    code = "params_invalid"


def render(template: str, params: Mapping[str, object]) -> str:
    """The SMS body for one notification: GSM-7, at most `MAX_SEGMENTS`, no control or format characters, and no
    phone number or link that came from a param. Placeholders are filled once; a param is never read as wording."""
    entry = CATALOGUE.get(template) if isinstance(template, str) else None
    if entry is None:
        raise RenderRefused("no wording for this template", "template_unknown")
    if not isinstance(params, Mapping):
        raise RenderRefused("params must be an object", detail={"reason": "not_an_object"})
    return _render(entry, params)


def _render(entry: Template, params: Mapping[str, object]) -> str:
    parts: list[str] = []
    vetted: list[tuple[int, int]] = []
    at = 0
    for literal, name in _compiled(entry.text):
        if literal.startswith(".") and parts and parts[-1].endswith("."):
            literal = literal[1:]
        parts.append(literal)
        at += len(literal)
        if name is None:
            continue
        raw = params.get(name)
        if raw is None:
            raise _refused(name, "missing")
        kind = entry.kind(name)
        value = kind.fill(name, raw)
        if kind.vetted:
            vetted.append((at, at + len(value)))
        parts.append(value)
        at += len(value)
    body = "".join(parts)
    reason = lure(body, vetted)
    if reason:
        raise RenderRefused("values and wording together read as a lure", detail={"reason": reason})
    try:
        return validate_body(body, max_segments=MAX_SEGMENTS)
    except SmsPermanent as e:
        raise RenderRefused("the notice does not fit an SMS", detail={"reason": e.code}) from None


_REFUSALS = {
    "missing": "a placeholder has no value",
    "not_text": "a placeholder is not text",
    "empty": "a placeholder is empty",
    "not_digits": "a placeholder is not a number of the expected length",
    "not_an_amount": "a placeholder is not a whole number of cents in range",
    "not_a_date": "a placeholder is not an ISO date",
}


def _refused(name: str, reason: str) -> RenderRefused:
    return RenderRefused(_REFUSALS[reason], detail={"param": name, "reason": reason})


def _cut(text: str, limit: int) -> str:
    """At most `limit` GSM-7 units, cut at a word where one is near, marked with `ELLIPSIS` (GSM-7, unlike U+2026,
    which would turn the whole message into UCS-2 and triple its cost). `text` is GSM-7 already."""
    if _units(text) <= limit:
        return text
    room, kept = limit - len(ELLIPSIS), []
    for ch in text:
        room -= _units(ch)
        if room < 0:
            break
        kept.append(ch)
    cut = "".join(kept)
    space = cut.rfind(" ")
    if space >= len(cut) * 2 // 3:
        cut = cut[:space]
    return cut.rstrip(" .,;:-") + ELLIPSIS


def _units(text: str) -> int:
    return gsm7_units(text) or 0


def _compiled(text: str) -> list[tuple[str, str | None]]:
    return [(literal, name) for literal, name, _, _ in Formatter().parse(text)]


def check_catalogue(catalogue: Mapping[str, Template]) -> None:
    """Refuses wording that is not GSM-7 or that carries a phone number or a link (our SMS never ask anyone to call
    or click, so a message that does is never ours), a placeholder that is not a bare name (`{a.b}`, `{a!r}` and
    `{a:>9}` would let wording reach into a value), a placeholder without a limit, and an entry that with every
    placeholder at its longest overruns `MAX_SEGMENTS` or runs a vetted number into other digits. Run at import, so
    a bad entry stops the process at start-up rather than a send."""
    for name, entry in catalogue.items():
        fields = []
        for _, field, spec, conversion in Formatter().parse(entry.text):
            if field is None:
                continue
            if not field.isidentifier() or spec or conversion:
                raise ValueError(f"{name}: placeholder {field!r} must be a bare name")
            fields.append(field)
        if sorted(fields) != sorted(entry.limits):
            raise ValueError(f"{name}: each placeholder appears once and has a limit")
        if gsm7_units(entry.text) is None:
            raise ValueError(f"{name}: the wording must be GSM-7")
        if lure(" ".join(literal for literal, _ in _compiled(entry.text))):
            raise ValueError(f"{name}: the wording must not carry a phone number or a link")
        try:
            _render(entry, {field: entry.kind(field).longest for field in fields})
        except RenderRefused as e:
            raise ValueError(f"{name}: with every placeholder at its longest, refused: {e.detail}") from None


check_catalogue(CATALOGUE)
