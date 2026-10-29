import re

import asyncpg


class RadaError(Exception):
    http_status = 500
    code = "internal"
    retryable = False

    def __init__(self, message: str = "", code: str | None = None, detail: dict | None = None):
        super().__init__(message or self.code)
        if code:
            self.code = code
        self.detail = detail or {}


class NotFound(RadaError):
    http_status = 404
    code = "not_found"


class Forbidden(RadaError):
    http_status = 403
    code = "forbidden"


class Conflict(RadaError):
    http_status = 409
    code = "conflict"


class Invalid(RadaError):
    http_status = 400
    code = "invalid"


class RateLimited(RadaError):
    http_status = 429
    code = "rate_limited"


class StepUpRequired(RadaError):
    http_status = 403
    code = "step_up_required"


class DbUnavailable(RadaError):
    http_status = 503
    code = "db_unavailable"
    retryable = True


class DbBusy(RadaError):
    """A transient conflict between transactions (deadlock, serialization, lock timeout): nothing is wrong with the
    call, and running it again is expected to succeed."""

    http_status = 503
    code = "db_busy"
    retryable = True


class GrantMissing(RadaError):
    code = "grant_missing"


UNAVAILABLE_SQLSTATES = frozenset({"57014", "57P01", "57P02", "57P03", "53300"})
BUSY_SQLSTATES = frozenset({"40P01", "40001", "55P03"})

BY_SQLSTATE = {
    "RD404": NotFound,
    "RD403": Forbidden,
    "RD409": Conflict,
    "RD400": Invalid,
    "RD429": RateLimited,
    "RD401": StepUpRequired,
    "23505": Conflict,
    "23503": Invalid,
    "23514": Invalid,
    "22P02": Invalid,
    "42501": GrantMissing,
}


def error_from_pg(e: asyncpg.PostgresError) -> RadaError:
    state = e.sqlstate or ""
    if state.startswith("08") or state in UNAVAILABLE_SQLSTATES:
        return DbUnavailable(type(e).__name__, detail={"sqlstate": state} if state else None)
    if state in BUSY_SQLSTATES:
        return DbBusy(type(e).__name__, detail={"sqlstate": state})
    cls = BY_SQLSTATE.get(state, RadaError)
    err = cls(e.message)
    hint = getattr(e, "hint", None)
    if hint:
        err.code = hint
    return err


CODE_GRAMMAR = re.compile(r"[a-z][a-z0-9_]{0,63}")
_WORD_BREAK = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def error_code(e: BaseException) -> str:
    """The code a failure is recorded and logged under: the error's own `code` when it fits the grammar the database
    enforces on every stored error (`^[a-z][a-z0-9_]{0,63}$`), else its type in snake case (`HTTPStatusError`
    becomes `http_status_error`). Never the message, which can carry payload data, a phone number or a key."""
    code = getattr(e, "code", None)
    if isinstance(code, str) and CODE_GRAMMAR.fullmatch(code):
        return code
    name = re.sub(r"[^a-z0-9_]", "", _WORD_BREAK.sub("_", type(e).__name__).lower()).strip("_")
    name = re.sub(r"_+", "_", name)
    if not name or not name[0].isalpha():
        name = "error_" + name
    return name[:64].rstrip("_")
