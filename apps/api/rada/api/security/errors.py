import logging
import re
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from rada.core.errors import CODE_GRAMMAR, RadaError

log = logging.getLogger("rada.api.security")

SQLSTATE = re.compile(r"[0-9A-Z]{5}")

HTTP_CODES = {
    400: "invalid",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "invalid",
    429: "rate_limited",
}

RETRY_AFTER_503_S = 30
RETRY_AFTER_BY_CODE_S = {"db_busy": 1}
# The one 503 a person can act on, and it names nothing internal: the email carrying their code was not sent.
SPOKEN_503_CODES = frozenset({"email_unavailable"})


class PayloadTooLarge(RadaError):
    http_status = 413
    code = "payload_too_large"


def request_id_of(request: Request) -> str:
    rid = getattr(request.state, "request_id", None)
    if not rid:
        rid = uuid.uuid4().hex
        request.state.request_id = rid
    return rid


def request_fields(request: Request) -> str:
    """Where a failure happened, for the log: the verb and the route's template, never the path as requested, which
    can carry an id or a callback's secret. A request no route matched has no template and says so."""
    route = getattr(request.scope.get("route"), "path", None)
    return f"method={request.method} route={route or '-'}"


def _word(value: object, grammar: re.Pattern[str]) -> str:
    return value if isinstance(value, str) and grammar.fullmatch(value) else "-"


def cause_fields(err: RadaError) -> str:
    """What failed underneath, as words that cannot carry data: the type of the error this one was raised from, the
    SQLSTATE and the stage a data-layer failure recorded. A value outside its grammar is dropped, never logged, and
    never the message, which can carry payload data, a phone number or a key."""
    cause = type(err.__cause__).__name__ if err.__cause__ is not None else "-"
    return (
        f"cause={cause} sqlstate={_word(err.detail.get('sqlstate'), SQLSTATE)}"
        f" stage={_word(err.detail.get('stage'), CODE_GRAMMAR)}"
    )


def envelope(
    status: int, code: str, request_id: str, *, fields: list[dict] | None = None, headers: dict[str, str] | None = None
) -> JSONResponse:
    body: dict = {"error": {"code": code, "status": status, "request_id": request_id}}
    if fields is not None:
        body["error"]["fields"] = fields
    return JSONResponse(body, status_code=status, headers=headers or {})


def _auth_headers(status: int, err: RadaError | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    if status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if status == 429:
        retry = getattr(err, "retry_after", None) or (err.detail.get("retry_after") if err else None) or 60
        headers["Retry-After"] = str(int(retry))
    return headers


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(RadaError)
    async def rada_error(request: Request, err: RadaError):
        status = err.http_status if 400 <= err.http_status < 600 else 500
        if status >= 500:
            # A 5xx code names one of our internals (`grant_missing`, `db_unavailable`,
            # `breach_check_unavailable`, `sms_budget_exhausted`), so the client never sees it unless it is in
            # SPOKEN_503_CODES: the precise code goes to the log and the envelope carries a generic one. 503
            # keeps its status because a client and a load balancer need the retry signal; everything else becomes
            # a flat 500. A transaction
            # conflict (`db_busy`) was rolled back and usually succeeds at once, so it asks for a 1 s retry; a
            # database that is down gets 30 s, so clients do not hammer it while it recovers.
            log.error(
                "request_id=%s code=%s status=%s %s %s",
                request_id_of(request),
                err.code,
                status,
                request_fields(request),
                cause_fields(err),
            )
            if status == 503:
                retry = RETRY_AFTER_BY_CODE_S.get(err.code, RETRY_AFTER_503_S)
                spoken = err.code if err.code in SPOKEN_503_CODES else "unavailable"
                return envelope(503, spoken, request_id_of(request), headers={"Retry-After": str(retry)})
            return envelope(500, "internal", request_id_of(request))
        return envelope(status, err.code, request_id_of(request), headers=_auth_headers(status, err))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, err: RequestValidationError):
        fields = [
            {"path": ".".join(str(p) for p in e.get("loc", ())), "type": e.get("type", "value_error")}
            for e in err.errors()
        ]
        return envelope(400, "invalid", request_id_of(request), fields=fields)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, err: StarletteHTTPException):
        status = err.status_code
        code = HTTP_CODES.get(status, "http_error" if status < 500 else "internal")
        if status >= 500:
            log.error("request_id=%s http=%s %s", request_id_of(request), status, request_fields(request))
            status, code = 500, "internal"
        headers = {k: v for k, v in (err.headers or {}).items() if k.lower() in ("allow", "retry-after")}
        headers.update(_auth_headers(status))
        return envelope(status, code, request_id_of(request), headers=headers)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, err: Exception):
        log.exception(
            "request_id=%s unhandled %s %s", request_id_of(request), type(err).__name__, request_fields(request)
        )
        return envelope(500, "internal", request_id_of(request))
