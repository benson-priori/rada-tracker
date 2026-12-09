"""`radactl ops env-check`: is the env file right for the units and timers this host runs?

Each problem is named by its key, or by its line number, and never by its value: the file holds every secret
Rada has, and this output lands in the deploy log. Messages that come from elsewhere (adapter selection, the
identity rules) still pass through `redact` before they are shown.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import UnionType
from typing import Any, get_args
from urllib.parse import parse_qs, urlsplit

from pydantic import SecretStr, ValidationError
from pydantic_settings import EnvSettingsSource, SettingsError

from rada.adapters.cli import selected_adapters
from rada.adapters.errors import AdapterError
from rada.core.settings import Settings
from rada.devices.tls import TlsMisconfigured, tls_endpoint
from rada.identity.service import otp_pepper, totp_box_optional
from rada.ops.canary import imei_problem
from rada.ops.drills import require_encrypted_upload
from rada.worker.compose import check as worker_check

ENV_FILE = Path("/etc/rada/env")
DEPLOY_KEYS = frozenset(
    {
        "RADA_API_HOSTNAME",
        "RADA_APP_DIR",
        "RADA_ARTEFACT_REPO",
        "RADA_ARTEFACT_TOKEN",
        "RADA_BOOTSTRAP_PROFILE",
        "RADA_DB_OWNER_DSN",
        "RADA_LEGACY_UNIT",
        "RADA_LOCAL_POSTGRES",
        "RADA_NOMINATIM_DOCKER",
        "RADA_PYTHON",
        "RADA_READY_TIMEOUT",
        "RADA_REPO",
        "RADA_SOURCE_DIR",
        "RADA_SSH_PORT",
        "RADA_TIMERS",
        "RADA_UNITS",
        "RADA_UPSTREAM_DNS",
        "RADA_WEB_ARTEFACT",
    }
)
ALWAYS = ("RADA_DB_ADMIN_DSN", "RADA_DB_OWNER_DSN", "RADA_ENVIRONMENT")
UNITS: Mapping[str, tuple[str, ...]] = {
    "rada-listener": ("RADA_DB_LISTENER_DSN",),
    "rada-api": ("RADA_DB_API_DSN", "RADA_OTP_PEPPER", "RADA_WEB_APP_URL"),
    "rada-worker": ("RADA_DB_WORKER_DSN",),
    "rada-web-office": (),
    "rada-web-owner": (),
}
TIMERS: Mapping[str, tuple[str, ...]] = {
    "rada-backup.timer": ("RADA_BACKUP_REMOTE", "RADA_BACKUP_AGE_RECIPIENT", "RADA_HEALTHCHECKS_PING_KEY"),
    "rada-canary.timer": ("RADA_CANARY_IMEI", "RADA_HEALTHCHECKS_PING_KEY"),
    "rada-restore-drill.timer": ("RADA_HEALTHCHECKS_PING_KEY",),
    "rada-sms-budget.timer": ("RADA_DB_WORKER_DSN", "RADA_HEALTHCHECKS_PING_KEY"),
}
COMPOSE_ADAPTERS = frozenset({"rada-api", "rada-worker"})
PROCESS_ROLES = {
    "RADA_DB_LISTENER_DSN": "rada_listener",
    "RADA_DB_API_DSN": "rada_api",
    "RADA_DB_WORKER_DSN": "rada_worker",
}
DSN_KEYS = ("RADA_DB_ADMIN_DSN", "RADA_DB_OWNER_DSN", *PROCESS_ROLES)
LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
LINE_RE = re.compile(r"(?P<key>[A-Za-z_][A-Za-z0-9_]*)=(?P<raw>.*)")
PLAIN_RE = re.compile(r"[A-Za-z0-9_./:@%+=,-]*")
QUOTED_RE = re.compile(r"'(?P<value>[^'\\$`]*)'")
FIELD_RE = re.compile(r'field "(?P<field>\w+)"')
REDACT_MIN = 4
SECRET_LENGTH = 16


@dataclass(frozen=True)
class Fault:
    where: str
    problem: str

    def __str__(self) -> str:
        return f"{self.where}: {self.problem}"


def setting_key(field: str) -> str:
    return f"RADA_{field.upper()}"


def known_keys() -> frozenset[str]:
    return frozenset(setting_key(field) for field in Settings.model_fields) | DEPLOY_KEYS


def secret_keys() -> frozenset[str]:
    def secret(annotation: Any) -> bool:
        return annotation is SecretStr or (isinstance(annotation, UnionType) and SecretStr in get_args(annotation))

    return frozenset(setting_key(name) for name, field in Settings.model_fields.items() if secret(field.annotation))


def unquote(raw: str) -> str | None:
    """The value bash (`set -a; . file`), systemd's EnvironmentFile and pydantic all read the same, or None."""
    if PLAIN_RE.fullmatch(raw):
        return raw
    quoted = QUOTED_RE.fullmatch(raw)
    return quoted["value"] if quoted else None


def parse(text: str) -> tuple[dict[str, str | None], list[Fault]]:
    """Every `KEY=value` line, the last one winning as it does for bash and systemd. A key whose value cannot be
    read the same by all three maps to None, so it is reported once, as unreadable, and never as missing."""
    values: dict[str, str | None] = {}
    lines: dict[str, int] = {}
    faults: list[Fault] = []
    for number, line in enumerate(text.split("\n"), 1):
        if line.endswith("\r"):
            faults.append(Fault(f"line {number}", "ends in a carriage return; save the file with LF line endings"))
            line = line[:-1]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = LINE_RE.fullmatch(line)
        if match is None:
            faults.append(Fault(f"line {number}", "is not KEY=value (no spaces around '=', no 'export')"))
            continue
        key = match["key"]
        if key in lines:
            faults.append(Fault(key, f"is set on lines {lines[key]} and {number}; keep one"))
        lines[key] = number
        values[key] = unquote(match["raw"])
        if values[key] is None:
            faults.append(
                Fault(
                    key,
                    f"on line {number} must be letters, digits and _ . / : @ % + = , - only, or else in single "
                    "quotes with no ' \\ $ or ` inside",
                )
            )
    return values, faults


class _Values(EnvSettingsSource):
    def __init__(self, settings_cls: type[Settings], values: Mapping[str, str]):
        self._values = values
        super().__init__(settings_cls)

    def _load_env_vars(self) -> Mapping[str, str | None]:
        return {key.lower(): value for key, value in self._values.items()}


def settings_from(values: Mapping[str, str]) -> Settings:
    class FromFile(Settings):
        @classmethod
        def settings_customise_sources(
            cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
        ):
            return (_Values(settings_cls, values),)

    return FromFile()


def load_settings(values: Mapping[str, str]) -> tuple[Settings, list[Fault]]:
    """The settings as a unit would see them. A key that fails validation is reported and left at its default,
    so every other check still runs."""
    remaining = dict(values)
    faults: list[Fault] = []
    while True:
        try:
            return settings_from(remaining), faults
        except ValidationError as e:
            bad: dict[str, str] = {}
            for error in e.errors(include_url=False, include_context=False, include_input=False):
                bad.setdefault(setting_key(str(error["loc"][0])), f"is invalid: {error['msg']}")
        except SettingsError as e:
            match = FIELD_RE.search(str(e))
            if match is None:
                raise
            bad = {setting_key(match["field"]): "is invalid: not valid JSON"}
        if not any(key in remaining for key in bad):
            raise RuntimeError("the settings stay invalid with every faulty key removed")
        for key, problem in bad.items():
            faults.append(Fault(key, problem))
            remaining.pop(key, None)


def raised(key: str, error: Exception) -> Fault:
    return Fault(key, str(error).removeprefix(f"{key} "))


def dsn_faults(key: str, dsn: str, database: str) -> list[Fault]:
    try:
        parts = urlsplit(dsn)
        host, _port = parts.hostname, parts.port
    except ValueError:
        return [Fault(key, "is not a postgresql:// URL")]
    if parts.scheme not in ("postgresql", "postgres") or not host:
        return [Fault(key, "is not a postgresql:// URL with a host")]
    faults = []
    role = PROCESS_ROLES.get(key)
    if role is not None and parts.username != role:
        faults.append(Fault(key, f"must log in as {role}"))
    if not parts.password:
        faults.append(Fault(key, "has no password"))
    if key != "RADA_DB_ADMIN_DSN" and parts.path.lstrip("/") != database:
        faults.append(Fault(key, "must name the database in RADA_DB_NAME"))
    if host not in LOOPBACK and parse_qs(parts.query).get("sslmode") != ["verify-full"]:
        faults.append(Fault(key, "reaches a remote host without sslmode=verify-full"))
    return faults


def adapter_faults(s: Settings) -> list[Fault]:
    """Adapter selection is the adapters' own rule, so it is asked rather than restated; it stops at the first
    adapter it cannot build."""
    try:
        selected_adapters(s)
    except AdapterError as e:
        if e.code == "unknown_adapter":
            valid = ", ".join(e.detail.get("valid", []))
            return [Fault(str(e.detail.get("setting", "adapters")), f"is not a known adapter; valid: {valid}")]
        return [Fault("adapters", f"{e.code}: {e}")]
    return []


def required(units: list[str], timers: list[str]) -> dict[str, str]:
    needed = dict.fromkeys(ALWAYS, "deploy.sh")
    for name in units:
        for key in UNITS.get(name, ()):
            needed.setdefault(key, name)
    for name in timers:
        for key in TIMERS.get(name, ()):
            needed.setdefault(key, name)
    return needed


def redact(faults: list[Fault], values: Mapping[str, str | None]) -> list[Fault]:
    known, secret = known_keys(), secret_keys()
    hidden = sorted(
        (
            (value, key)
            for key, value in values.items()
            if value
            and len(value) >= REDACT_MIN
            and (
                key in secret
                or key.endswith("_DSN")
                or key not in known
                or (len(value) >= SECRET_LENGTH and key not in ("RADA_UNITS", "RADA_TIMERS"))
            )
        ),
        key=lambda pair: -len(pair[0]),
    )

    def clean(text: str) -> str:
        for value, key in hidden:
            text = text.replace(value, f"<{key}>")
        return text

    return [Fault(clean(f.where), clean(f.problem)) for f in faults]


def check_text(text: str) -> list[Fault]:
    values, faults = parse(text)
    known = known_keys()
    faults += [
        Fault(key, "is not a key Rada reads; a misspelt key leaves its default in force")
        for key in values
        if key.startswith("RADA_") and key not in known
    ]
    readable = {key: value for key, value in values.items() if value is not None}
    s, invalid = load_settings(readable)
    faults += invalid

    units = (readable.get("RADA_UNITS") or "rada-listener").split()
    timers = (readable.get("RADA_TIMERS") or "").split()
    if any(name not in UNITS for name in units):
        faults.append(Fault("RADA_UNITS", f"names a unit Rada does not have; units: {' '.join(UNITS)}"))
    if any(name not in TIMERS for name in timers):
        faults.append(Fault("RADA_TIMERS", f"names a timer Rada does not have; timers: {' '.join(TIMERS)}"))

    needed = required(units, timers)
    missing = {key for key in needed if values.get(key, "") == ""}
    faults += [Fault(key, f"is required by {who}") for key, who in needed.items() if key in missing]
    judged = missing | {key for key, value in values.items() if value is None} | {f.where for f in invalid}
    faults += [f for f in value_faults(s, readable, units) if f.where not in judged]
    return redact(faults, values)


def value_faults(s: Settings, values: Mapping[str, str], units: list[str]) -> list[Fault]:
    faults: list[Fault] = []
    for key in DSN_KEYS:
        if dsn := values.get(key):
            faults += dsn_faults(key, dsn, s.db_name)
    if values.get("RADA_ENVIRONMENT") and s.environment in ("dev", "test"):
        faults.append(Fault("RADA_ENVIRONMENT", "dev and test are for a laptop and CI, not a host"))
    if s.allow_db_reset:
        faults.append(Fault("RADA_ALLOW_DB_RESET", "lets `radactl db reset` drop a database on any port"))
    if "RADA_OPS_PORT" in values:
        faults.append(Fault("RADA_OPS_PORT", "is set by each unit, which ignores this file's value; remove it"))
    if "rada-api" in units:
        for key, rule in (("RADA_OTP_PEPPER", otp_pepper), ("RADA_TOTP_KEY", totp_box_optional)):
            try:
                rule(s)
            except (RuntimeError, ValueError) as e:
                faults.append(raised(key, e))
        for key, url in (
            ("RADA_WEB_APP_URL", s.web_app_url),
            ("RADA_OFFICE_APP_URL", s.office_app_url),
            ("RADA_MAP_STYLE_URL", s.map_style_url),
        ):
            if url and not url.startswith("https://"):
                faults.append(Fault(key, "must be https on a host; a local http address is for a laptop"))
    try:
        require_encrypted_upload(s)
    except RuntimeError as e:
        faults.append(raised("RADA_BACKUP_AGE_RECIPIENT", e))
    if s.canary_imei and (problem := imei_problem(s.canary_imei)):
        faults.append(Fault("RADA_CANARY_IMEI", problem))
    if s.sentry_dsn and not (s.pii_hash_key and s.pii_hash_key.get_secret_value()):
        faults.append(Fault("RADA_PII_HASH_KEY", "is required when RADA_SENTRY_DSN is set; it keys the PII hashes"))
    if "rada-listener" in units:
        try:
            endpoint = tls_endpoint(s)
            if endpoint is not None:
                endpoint.context()
        except TlsMisconfigured as e:
            faults.append(Fault(e.key, e.problem))
    if COMPOSE_ADAPTERS.intersection(units):
        faults += adapter_faults(s)
    if "rada-worker" in units:
        try:
            worker_check(s)
        except ValueError as e:
            code = str(e).split(":", 1)[0]
            faults.append(Fault("worker", f"{code}: the worker refuses to start with these RADA_WORKER_* values"))
    return faults


def check_file(path: Path) -> list[Fault]:
    try:
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return [Fault(str(path), "does not exist")]
    except PermissionError:
        return [Fault(str(path), "cannot be read; run as root")]
    except UnicodeDecodeError:
        return [Fault(str(path), "is not UTF-8")]
    return check_text(text)
