"""SMS wording: every text Rada sends by SMS, the rules a wording must keep, and the one function that fills it in.

Staff edit each wording from the staff panel. The seed held here is the user's approved text: it seeds the
database's table, a revert writes it back, and the reader falls back to it whenever the stored text cannot be used.
A wording is checked when staff save it (`validate`) and again by the reader before every send, so a row changed
behind the API's back still cannot reach a phone.

Each placeholder has a limit: the most GSM-7 units of free text it may take, or a typed kind (`Digits`, `Money`,
`Day`, `Link`) whose grammar bounds it. An alert's own sentence (its title and body) is written by the rule that
raised it, in SQL, so the alert list and the SMS say the same thing.
"""

import asyncio
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import ClassVar, Protocol

from rada.adapters.sms.port import SmsPermanent, gsm7_units, validate_body
from rada.adapters.validation import lure, one_line
from rada.core.db import Db
from rada.core.errors import Invalid, NotFound, error_code

log = logging.getLogger("rada.adapters.sms.wording")

MAX_SEGMENTS = 2
"""One SMS costs at most two segments: every wording is rendered with each placeholder at its longest."""
MAX_PARAM_CHARS = 4096
"""The database refuses params over 4 KiB; a larger value is cut before any work is done on it."""
MAX_WORDING_CHARS = 1000
"""Longer than any wording that fits `MAX_SEGMENTS`; refused before any parsing is done on it."""
GET = "core.sms_wording_get"


class Kind(Protocol):
    """How one placeholder's value is checked and written. `fill` gives the text or raises `RenderRefused` naming
    the placeholder; `longest` is the widest value it accepts. A `vetted` kind's text has passed its own stricter
    grammar, so the message's phone and link checks pass over it, though not over digits or a link run into it."""

    vetted: ClassVar[bool]

    @property
    def longest(self) -> object: ...

    def fill(self, name: str, raw: object) -> str: ...


@dataclass(frozen=True)
class Template:
    """A wording's text with its placeholders' limits; `render` fills it in."""

    text: str
    limits: Mapping[str, "int | Kind"]

    def kind(self, name: str) -> Kind:
        """The placeholder's kind; a bare number is free text of at most that many GSM-7 units."""
        limit = self.limits[name]
        return Text(limit) if isinstance(limit, int) else limit

    def render(self, params: Mapping[str, object]) -> str:
        """The SMS body: GSM-7, at most `MAX_SEGMENTS`, no control or format characters, and no phone number or link
        that came from a param. Placeholders are filled once; a param is never read as wording."""
        if not isinstance(params, Mapping):
            raise RenderRefused("params must be an object", detail={"reason": "not_an_object"})
        parts: list[str] = []
        vetted: list[tuple[int, int]] = []
        at = 0
        for literal, name in _pieces(self.text):
            if literal.startswith(".") and parts and parts[-1].endswith("."):
                literal = literal[1:]
            parts.append(literal)
            at += len(literal)
            if name is None:
                continue
            raw = params.get(name)
            if raw is None:
                raise _refused(name, "missing")
            kind = self.kind(name)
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
            raise RenderRefused("the message does not fit an SMS", detail={"reason": e.code}) from None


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
    """A number the reader types back, such as a paybill, an account number or a sign-in code: `fewest` to `most`
    ASCII digits, given as text so a leading zero survives, never cut. Seven digits at most, shorter than a Kenyan
    mobile number, which is why the phone check passes over it; only values from the platform's own records belong
    here."""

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


_LINK = re.compile(
    r"(https://[a-z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*(#[A-Za-z0-9_-]+)?"
)


@dataclass(frozen=True)
class Link:
    """A link the platform builds, such as the invite's: the web app's address in the grammar `web_app_url` takes,
    a path, and a `#` fragment, at most `most` GSM-7 units, never cut. No query and no userinfo, so nothing rides
    in it but our host and a path. Vetted, so the message's link and phone checks pass over it; only a link built
    from the platform's own settings belongs here, never one a person typed."""

    most: int = 90
    vetted: ClassVar[bool] = True

    @property
    def longest(self) -> str:
        return "https://" + "a" * (self.most - len("https://"))

    def fill(self, name: str, raw: object) -> str:
        if isinstance(raw, str) and len(raw) <= self.most and _LINK.fullmatch(raw) and _units(raw) <= self.most:
            return raw
        raise _refused(name, "not_a_link")


ELLIPSIS = "..."
_SINGLE_QUOTES = (0x2018, 0x2019, 0x201A, 0x201B)
_DOUBLE_QUOTES = (0x201C, 0x201D, 0x201E)
_DASHES = (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212)
_GSM7_FORMS = str.maketrans(
    {chr(c): "'" for c in _SINGLE_QUOTES} | {chr(c): '"' for c in _DOUBLE_QUOTES} | {chr(c): "-" for c in _DASHES}
)
"""Typographic quotes and dashes have GSM-7 twins; one left in would turn the whole message into UCS-2."""


class RenderRefused(Invalid):
    """The message cannot be written: `template_unknown`, or `params_invalid` with `detail` naming the placeholder
    and the reason. Never carries a param's value, which may be the very text being refused."""

    code = "params_invalid"


_WORDING_RULES = {
    "empty": "the wording is empty",
    "too_long": f"the wording is over {MAX_WORDING_CHARS} characters",
    "placeholder_not_bare": "a placeholder is not a bare {name}, or a brace stands alone",
    "placeholders_changed": "the wording must use each of its placeholders exactly once, and no other",
    "not_gsm7": "the wording has a character outside GSM-7",
    "control_characters": "the wording has a line break or a control character",
    "opening_not_rada": "the wording must open with the word Rada",
    "fixed_clause_missing": "the wording has lost a clause it must keep",
    "phone_shaped": "the wording carries a phone number",
    "link": "the wording carries a link, or its link placeholder does not stand alone",
    "number": "the wording carries a number; numbers come only from their placeholders",
    "too_many_segments": f"with every placeholder at its longest, the wording needs more than {MAX_SEGMENTS} SMS",
    "placeholder_glued": "a placeholder runs into a letter or digit of the wording",
}


class WordingRefused(Invalid):
    """A wording staff may not save, or a stored one the reader will not send. `code` is the rule it breaks, one of
    `_WORDING_RULES`. Never carries the text, which may be the very lure being refused."""

    def __init__(self, reason: str):
        super().__init__(_WORDING_RULES[reason], reason)


_OPENING = re.compile(r"Rada\b")
_NUMBER = re.compile(r"(?:[0-9][\s.\-]?){3,}|[*#][\s.\-]?[0-9]|[0-9][\s.\-]?[*#]")
"""Three digits however spaced, or a digit beside `*` or `#`: a till, a short code or a USSD string, too short for
`lure`'s phone check but enough to send a reader's money or reply elsewhere."""
_AFTER_LINK = ".,;!?)"


@dataclass(frozen=True)
class Wording:
    """One SMS staff may reword: its approved `seed`, each placeholder's limit, the clauses every text of it must
    keep word for word, and whether it is `guarded`: an identity message (sign-in, invite, phone change) or one that
    says where to pay, which only trusted staff may change and whose change alerts the other staff."""

    seed: str
    limits: Mapping[str, "int | Kind"]
    keeps: tuple[str, ...] = ()
    guarded: bool = False

    @property
    def placeholders(self) -> tuple[str, ...]:
        return tuple(sorted(self.limits))

    @property
    def seeded(self) -> Template:
        return Template(self.seed, self.limits)

    def template(self, text: object) -> Template:
        """`text` as this wording's template, or `WordingRefused` with the first rule it breaks, checked in order:
        empty, too long, a placeholder that is not bare, a placeholder set other than this wording's, not GSM-7, a
        line break, an opening other than the word Rada, a kept clause missing, a phone number, a link or any other
        number in the wording itself, a link placeholder glued to the text around it, a render with every
        placeholder at its longest (a lure made only once filled in, or too many segments), and last any placeholder
        run into a letter or digit, which a real value could join into a link the longest value does not show."""
        if not isinstance(text, str) or not text.strip():
            raise WordingRefused("empty")
        if len(text) > MAX_WORDING_CHARS:
            raise WordingRefused("too_long")
        pieces = _pieces(text)
        literals = [literal for literal, _ in pieces]
        if any("{" in literal or "}" in literal for literal in literals):
            raise WordingRefused("placeholder_not_bare")
        if tuple(sorted(name for _, name in pieces if name is not None)) != self.placeholders:
            raise WordingRefused("placeholders_changed")
        if gsm7_units(text) is None:
            raise WordingRefused("not_gsm7")
        if "\n" in text or "\r" in text:
            raise WordingRefused("control_characters")
        if not _OPENING.match(text):
            raise WordingRefused("opening_not_rada")
        if not all(keep in text for keep in self.keeps):
            raise WordingRefused("fixed_clause_missing")
        joined = " ".join(literals)
        reason = lure(joined)
        if reason:
            raise WordingRefused(reason)
        if _NUMBER.search(joined):
            raise WordingRefused("number")
        links = [i for i, (_, name) in enumerate(pieces) if isinstance(self.limits.get(name or ""), Link)]
        if not all(_stands_alone(pieces, i) for i in links):
            raise WordingRefused("link")
        template = Template(text, self.limits)
        try:
            template.render({name: template.kind(name).longest for name in self.limits})
        except RenderRefused as e:
            reason = e.detail.get("reason")
            if reason not in _WORDING_RULES:
                raise
            raise WordingRefused(reason) from None
        if any(_glued(pieces, i) for i, (_, name) in enumerate(pieces) if name is not None):
            raise WordingRefused("placeholder_glued")
        return template


_BILL = {"account": Digits(6, 6), "amount_cents": Money(), "due_on": Day(), "paybill": Digits(5, 7)}
_PAY = " Pay by M-Pesa to paybill {paybill}, account {account}."
_CODE = "Rada code: {code}. It expires in 5 minutes. Never share it with anyone."
_SIGN_IN_CODE = "Rada code: {code}. It expires in 10 minutes. Never share it with anyone."
_NEVER_SHARE = ("Never share it with anyone.",)

CATALOGUE: Mapping[str, Wording] = {
    "alert.no_payment": Wording("Rada alert: {title}. {body}", {"title": 120, "body": 160}),
    "alert.low_payment": Wording("Rada: {title}. {body}", {"title": 120, "body": 160}),
    "alert.payment_target_missing": Wording("Rada: {title}. {body}", {"title": 120, "body": 160}),
    "alert.tracker_silent": Wording("Rada: {title}. {body}", {"title": 120, "body": 160}),
    "alert.idle_at_terminus": Wording("Rada: {title}. {body}", {"title": 120, "body": 160}),
    "install.vehicle_live": Wording(
        "Rada: tracking is live on {plate}. Open the Rada app to see it on the map.", {"plate": 16}
    ),
    "billing.invoice_issued": Wording(
        "Rada: your invoice of {amount_cents} is ready, due on {due_on}." + _PAY, _BILL, guarded=True
    ),
    "billing.invoice_due_soon": Wording(
        "Rada reminder: {amount_cents} is due on {due_on}." + _PAY, _BILL, guarded=True
    ),
    "billing.invoice_due": Wording("Rada: {amount_cents} is due today, {due_on}." + _PAY, _BILL, guarded=True),
    "billing.invoice_overdue": Wording(
        "Rada: {amount_cents} is due now, unpaid since {due_on}." + _PAY + " Features drop to Basic on {pause_on}.",
        {**_BILL, "pause_on": Day()},
        guarded=True,
    ),
    "billing.features_paused": Wording(
        "Rada: your account is on Basic features until {amount_cents} is paid." + _PAY,
        {name: kind for name, kind in _BILL.items() if name != "due_on"},
        guarded=True,
    ),
    "identity.sign_in_code": Wording(_SIGN_IN_CODE, {"code": Digits(6, 6)}, _NEVER_SHARE, guarded=True),
    "identity.phone_change_code": Wording(_CODE, {"code": Digits(6, 6)}, _NEVER_SHARE, guarded=True),
    "identity.step_up_code": Wording(_CODE, {"code": Digits(6, 6)}, _NEVER_SHARE, guarded=True),
    "identity.invite": Wording(
        "Rada: {name} invited you to {fleet} as {role}. Open {link} and sign in with this number. "
        "The invite expires in 3 days.",
        {"name": 30, "fleet": 30, "role": 10, "link": Link(90)},
        guarded=True,
    ),
    "tenancy.transfer_offer": Wording(
        "Rada: {name} wants to hand the fleet {fleet} to you. Sign in at {link} to accept. "
        "The Rada office will call you to confirm.",
        {"name": 30, "fleet": 30, "link": Link(90)},
        ("The Rada office will call you to confirm.",),
        guarded=True,
    ),
    "tenancy.transfer_started_owner": Wording(
        "Rada: you started handing the fleet {fleet} to a new owner. If this wasn't you, call the Rada office now.",
        {"fleet": 30},
        ("If this wasn't you, call the Rada office now.",),
        guarded=True,
    ),
    "tenancy.ownership_transferred": Wording(
        "Rada: ownership of the fleet {fleet} has moved to {new_owner}.",
        {"fleet": 30, "new_owner": 30},
        guarded=True,
    ),
    "identity.phone_approved": Wording(
        "Rada: the office approved your new phone. Open the Rada app on it and request a sign-in code. "
        "Your old phone is signed out.",
        {},
        ("Your old phone is signed out.",),
        guarded=True,
    ),
    "identity.phone_changed": Wording(
        "Rada: the phone number on your Rada account was changed to a number ending {new_last3}. "
        "If you did not do this, call Rada support at once.",
        {"new_last3": Digits(3, 3)},
        ("If you did not do this, call Rada support at once.",),
        guarded=True,
    ),
    "security.alert": Wording(
        "Rada security alert ({severity}): {rule}. Check the staff panel now.",
        {"severity": 8, "rule": 60},
        ("Check the staff panel now.",),
        guarded=True,
    ),
}


def validate(key: object, text: object) -> Template:
    """The template staff may save as `key`'s wording: `NotFound wording_not_found` for a key outside the
    catalogue, else `WordingRefused` naming the rule `text` breaks. Store `template.text`."""
    wording = CATALOGUE.get(key) if isinstance(key, str) else None
    if wording is None:
        raise NotFound("no SMS wording has this key", "wording_not_found")
    return wording.template(text)


class Wordings(Protocol):
    """Where a sender reads the template for one SMS. Raises only `RenderRefused template_unknown`, for a key
    outside the catalogue."""

    async def template(self, key: str) -> Template: ...


class SeedWordings:
    """Every wording as seeded, read from no store: for tests, and for code with no database."""

    async def template(self, key: str) -> Template:
        return _wording(key).seeded


class SmsWordings:
    """The wording staff last saved, read from the database at every send with no cache, so a change reaches the
    next SMS. The read is bounded by `timeout`; on a failed or slow read, a missing row, or a stored text `validate`
    refuses, the SMS goes out in the seed's words and `sms.wording_fallback` is logged with the reason (never the
    text). A message is never held back for want of its wording."""

    def __init__(self, db: Db, timeout: float = 2.0):
        if timeout <= 0:
            raise ValueError("timeout is above 0")
        self.db = db
        self.timeout = timeout

    async def template(self, key: str) -> Template:
        wording = _wording(key)
        try:
            async with asyncio.timeout(self.timeout):
                row = await self.db.call_one(GET, key)
        except TimeoutError:
            return _fallback(key, wording, "timeout")
        except Exception as e:
            return _fallback(key, wording, "unavailable", error_code(e))
        if row is None:
            return _fallback(key, wording, "missing")
        try:
            return wording.template(row.get("text"))
        except (WordingRefused, RenderRefused) as e:
            return _fallback(key, wording, "refused", e.code)


def _fallback(key: str, wording: Wording, reason: str, error: str | None = None) -> Template:
    fields = {"event": "sms.wording_fallback", "key": key, "reason": reason, "error": error}
    log.warning("sms wording fell back to the seed", extra=fields)
    return wording.seeded


def _wording(key: object) -> Wording:
    wording = CATALOGUE.get(key) if isinstance(key, str) else None
    if wording is None:
        raise RenderRefused("no wording for this template", "template_unknown")
    return wording


_REFUSALS = {
    "missing": "a placeholder has no value",
    "not_text": "a placeholder is not text",
    "empty": "a placeholder is empty",
    "not_digits": "a placeholder is not a number of the expected length",
    "not_an_amount": "a placeholder is not a whole number of cents in range",
    "not_a_date": "a placeholder is not an ISO date",
    "not_a_link": "a placeholder is not a link the platform builds",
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


_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _pieces(text: str) -> list[tuple[str, str | None]]:
    """`text` as (literal, placeholder) pairs, the last placeholder None. The one parse both `validate` and
    `render` use: a placeholder is a bare ASCII name in braces, and any other brace is literal text."""
    split = _PLACEHOLDER.split(text)
    return [(split[i], split[i + 1] if i + 1 < len(split) else None) for i in range(0, len(split), 2)]


def _stands_alone(pieces: list[tuple[str, str | None]], i: int) -> bool:
    """Whether the link placeholder of `pieces[i]` has a space or `(` before it and, past any closing punctuation,
    a space or the end of the text after it. Text glued to a link moves its host or rides in its path."""
    after, last = pieces[i + 1][0], pieces[i + 1][1] is None
    rest = after.lstrip(_AFTER_LINK)
    return pieces[i][0].endswith((" ", "(")) and (rest.startswith(" ") or (last and not rest))


def _glued(pieces: list[tuple[str, str | None]], i: int) -> bool:
    """Whether the placeholder of `pieces[i]` touches a letter or digit of the wording: `{body}AA` passes at the
    longest value but sends `time.AA`, a link, when the body ends with a full stop."""
    return pieces[i][0][-1:].isalnum() or pieces[i + 1][0][:1].isalnum()


def _check_seeds() -> None:
    """Every seed passes its own wording's rules. Run at import, so a bad seed stops the process at start-up
    rather than a send."""
    for key, wording in CATALOGUE.items():
        try:
            wording.template(wording.seed)
        except WordingRefused as e:
            raise ValueError(f"{key}: the seed is refused: {e.code}") from None


_check_seeds()
