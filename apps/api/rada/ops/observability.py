import contextvars
import hashlib
import inspect
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any, TextIO

from rada.core.settings import ROOT, Settings, settings

PHONE_RE = re.compile(r"(?<![\w+])(?:\+?254|0)[17]\d{8}(?!\d)")
IMEI_RE = re.compile(r"(?<!\d)\d{15}(?!\d)")
CREDENTIAL_PARAM = "|".join(
    (
        "key",
        "api_?key",
        "access_?key",
        "token",
        "access_?token",
        "refresh_?token",
        "secret",
        "client_?secret",
        "password",
        "passwd",
        "pwd",
        "passkey",
        "auth",
        "authorization",
        "credential",
        "sig",
        "signature",
    )
)
QUERY_CREDENTIAL_RE = re.compile(rf"([?&](?:{CREDENTIAL_PARAM})=)[^&\s\"'<>]+", re.IGNORECASE)
# Compound names that never appear in prose, so they are redacted wherever they are, not only after ? or &.
# The generic ones above (key, token, auth, sig) are deliberately left to the query rule: "key=value" is a
# normal thing to write in a sentence, and redacting it would make ordinary log lines unreadable.
UNAMBIGUOUS_PARAM = "|".join(
    (
        "api_?key",
        "access_?key",
        "access_?token",
        "refresh_?token",
        "client_?secret",
        "passkey",
        "password",
        "passwd",
        "authorization",
        "credential",
    )
)
BARE_CREDENTIAL_RE = re.compile(rf"\b((?:{UNAMBIGUOUS_PARAM})=)[^&\s\"'<>]+", re.IGNORECASE)
# hc-ping.com carries the ping key as the first path segment, so a query-string rule would not catch it.
PATH_CREDENTIAL_RE = re.compile(r"(hc-ping\.com/)[^/\s\"'<>]+", re.IGNORECASE)
# Session tokens issued by rada/identity (the prefixes the security track's gitleaks rule covers). Nothing
# should log a bearer token, which is why this is a safety net rather than a feature.
SESSION_TOKEN_RE = re.compile(r"\brada_(?:at|rt|lt|ds|su)_[A-Za-z0-9_-]{20,}")
BASE_FIELDS = ("ts", "level", "logger", "msg", "process", "release", "pid")
_RECORD_FIELDS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime", "taskName"}
_context: contextvars.ContextVar[Mapping[str, Any]] = contextvars.ContextVar(
    "rada_log_context", default=MappingProxyType({})
)


def pii_hash(value: str, key: bytes = b"") -> str:
    return hashlib.blake2b(value.encode("utf-8"), key=key, digest_size=6).hexdigest()


def normalise_phone(text: str) -> str:
    digits = text.lstrip("+")
    return "254" + digits[1:] if digits.startswith("0") else digits


def scrub_text(text: str, key: bytes = b"") -> str:
    """Hash IMEIs and Kenyan phone numbers, and redact credentials carried in a URL's query string.

    The query-string rule is defence in depth rather than a fix: an adapter that puts a provider key in a URL
    should not let that URL reach an exception message in the first place, which is where it is fixed. This
    rule means the next provider that needs a credential in a URL inherits the protection instead of the
    exposure, and it costs one substitution per logged string.
    """
    text = QUERY_CREDENTIAL_RE.sub(r"\1REDACTED", text)
    text = BARE_CREDENTIAL_RE.sub(r"\1REDACTED", text)
    text = PATH_CREDENTIAL_RE.sub(r"\1REDACTED", text)
    text = SESSION_TOKEN_RE.sub("session:REDACTED", text)
    text = IMEI_RE.sub(lambda m: "imei:" + pii_hash(m.group(0), key), text)
    return PHONE_RE.sub(lambda m: "phone:" + pii_hash(normalise_phone(m.group(0)), key), text)


def scrub(obj: Any, key: bytes = b"") -> Any:
    if isinstance(obj, str):
        return scrub_text(obj, key)
    if isinstance(obj, Mapping):
        return {k: scrub(v, key) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v, key) for v in obj]
    if isinstance(obj, tuple):
        return tuple(scrub(v, key) for v in obj)
    return obj


def log_context() -> Mapping[str, Any]:
    return _context.get()


@contextmanager
def bind(**fields: Any) -> Iterator[None]:
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def _extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    return {k: v for k, v in vars(record).items() if k not in _RECORD_FIELDS and not k.startswith("_")}


class JsonFormatter(logging.Formatter):
    def __init__(self, process: str, release: str):
        super().__init__()
        self.process = process
        self.release = release

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {}
        out.update(_context.get())
        out.update(_extra_fields(record))
        ts = datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds")
        out.update(
            ts=ts.replace("+00:00", "Z"),
            level=record.levelname.lower(),
            logger=record.name,
            msg=record.getMessage(),
            process=self.process,
            release=self.release,
            pid=record.process,
        )
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str, ensure_ascii=False, separators=(",", ":"))


class TextFormatter(logging.Formatter):
    def __init__(self, process: str, release: str):
        super().__init__("%(asctime)s %(levelname)s %(name)s %(message)s")
        self.process = process

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        fields = {**_context.get(), **_extra_fields(record)}
        if fields:
            line += " " + " ".join(f"{k}={v}" for k, v in fields.items())
        return line


def release_sha(s: Settings | None = None) -> str:
    s = s or settings()
    if s.release:
        return s.release
    marker = ROOT / "RELEASE"
    if marker.is_file():
        text = marker.read_text(encoding="utf-8").strip()
        if text:
            return text
    if (ROOT / ".git").exists():
        try:
            out = subprocess.run(
                ["git", "-C", str(ROOT), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True, timeout=2
            )
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return "dev"


@dataclass(frozen=True)
class Observability:
    process: str
    release: str
    environment: str
    sentry_enabled: bool


def configure(
    process_name: str, *, s: Settings | None = None, stream: TextIO | None = None, sentry_transport: Any = None
) -> Observability:
    s = s or settings()
    release = release_sha(s)
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(stream or sys.stdout)
    formatter_cls = JsonFormatter if s.log_format == "json" else TextFormatter
    handler.setFormatter(formatter_cls(process_name, release))
    root.addHandler(handler)
    root.setLevel(s.log_level.upper())
    logging.captureWarnings(True)
    for noisy in ("asyncio", "urllib3", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(max(logging.WARNING, root.level))
    dsn = s.sentry_dsn or os.environ.get("SENTRY_DSN") or None
    enabled = _configure_sentry(process_name, release, s, dsn, sentry_transport)
    return Observability(process_name, release, s.environment, enabled)


NO_DATA_COLLECTION: dict[str, Any] = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "stack_frame_variables": False,
}


def _collection_options() -> dict[str, Any]:
    from sentry_sdk.consts import ClientConstructor

    if "data_collection" in inspect.signature(ClientConstructor.__init__).parameters:
        return {"data_collection": NO_DATA_COLLECTION}
    return {"send_default_pii": False}


def _configure_sentry(process_name: str, release: str, s: Settings, dsn: str | None, transport: Any) -> bool:
    if not dsn:
        if "sentry_sdk" in sys.modules:
            sys.modules["sentry_sdk"].get_global_scope().set_client(None)
        return False
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration

    key = s.pii_hash_key.get_secret_value().encode("utf-8") if s.pii_hash_key else b""
    sentry_sdk.init(
        dsn=dsn,
        release=release,
        environment=s.environment,
        before_send=lambda event, hint: scrub(event, key),
        before_breadcrumb=lambda crumb, hint: scrub(crumb, key),
        traces_sample_rate=s.sentry_traces_sample_rate,
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
        max_breadcrumbs=50,
        transport=transport,
        **_collection_options(),
    )
    sentry_sdk.get_global_scope().set_tag("process", process_name)
    return True
