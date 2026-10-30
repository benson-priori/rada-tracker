import re
import unicodedata
from collections.abc import Sequence

IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9:_.\-]{1,128}")
IDEMPOTENCY_KEY_RULE = "idempotency key must be 1 to 128 characters of [A-Za-z0-9:_.-]"

PHONE_LIKE = re.compile(r"(?:\d[\s.\-]?){7,}")
LINK = re.compile(r"(?i)[a-z][a-z0-9+.\-]*://|\bwww\.\w|\b[a-z0-9\-]+\.[a-z]{2,}(?:/|\b)")
_LINE_BREAKS = "\n\r\t\v\f" + chr(0x85) + chr(0x2028) + chr(0x2029)
_WS = re.compile(r"\s+")


DAMM = (
    (0, 3, 1, 7, 5, 9, 8, 6, 4, 2),
    (7, 0, 9, 2, 1, 5, 4, 8, 6, 3),
    (4, 2, 0, 6, 8, 7, 1, 3, 5, 9),
    (1, 7, 5, 0, 9, 8, 3, 4, 2, 6),
    (6, 1, 2, 3, 0, 4, 5, 9, 7, 8),
    (3, 6, 7, 4, 2, 0, 9, 5, 8, 1),
    (5, 8, 6, 9, 7, 2, 0, 1, 3, 4),
    (8, 9, 4, 5, 3, 6, 2, 0, 1, 7),
    (9, 4, 3, 8, 6, 1, 7, 2, 0, 5),
    (2, 5, 8, 1, 4, 3, 6, 7, 9, 0),
)
"""Damm's weakly totally anti-symmetric quasigroup of order 10: a check digit from it catches every single wrong
digit and every swap of two neighbours, so a mistyped reference fails rather than naming someone else's account.
The database keeps the same table; `tests/adapters/vectors/damm.json` holds the vectors both are tested against."""


def damm_digit(digits: str) -> str:
    """The check digit that makes `digits` followed by it pass `damm_ok`. `digits` is ASCII digits."""
    if not (digits.isascii() and digits.isdigit()):
        raise ValueError("damm_digit takes ASCII digits")
    interim = 0
    for d in digits:
        interim = DAMM[interim][int(d)]
    return str(interim)


def damm_ok(number: object) -> bool:
    """Whether `number` is ASCII digits, at least two, whose last is the Damm check digit of the rest."""
    return (
        isinstance(number, str)
        and len(number) >= 2
        and number.isascii()
        and number.isdigit()
        and damm_digit(number) == "0"
    )


def idempotency_key_ok(key: object) -> bool:
    """`fullmatch`, because `$` in `match` also accepts a trailing newline that the database's grammar refuses."""
    return isinstance(key, str) and IDEMPOTENCY_KEY.fullmatch(key) is not None


def one_line(value: object) -> str:
    """Outside text made fit to sit inside a message we send: compatibility forms folded (full-width digits become
    digits, so they cannot slip past `lure`), line breaks turned into spaces so the text cannot forge extra lines,
    control, format and unassigned characters (bidi overrides, zero-width joiners, the reserved bidi slot U+2065)
    removed, whitespace collapsed."""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = "".join(" " if ch in _LINE_BREAKS else ch for ch in text)
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf", "Cn"))
    return _WS.sub(" ", text).strip()


def lure(text: str, allowed: Sequence[tuple[int, int]] = ()) -> str | None:
    """Why `text` must not reach a recipient: `phone_shaped` (seven or more digits, however spaced) or `link`; None
    when it may. A number to call or a link to follow in a message we send is a lure, whoever wrote it.

    A digit run or a link lying wholly inside one `allowed` span (start, end) of `text` is passed over: a value its
    own stricter grammar has already checked, such as a paybill the reader must type or the invite link the platform
    built. Digits or a link run into it from outside the span make one match with it, and that match is refused."""
    for run in PHONE_LIKE.finditer(text):
        end = run.end() if run.group()[-1].isdigit() else run.end() - 1
        if not _inside(run.start(), end, allowed):
            return "phone_shaped"
    if any(not _inside(link.start(), link.end(), allowed) for link in LINK.finditer(text)):
        return "link"
    return None


def _inside(begin: int, end: int, allowed: Sequence[tuple[int, int]]) -> bool:
    return any(start <= begin and end <= stop for start, stop in allowed)
