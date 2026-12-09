import ipaddress
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RADA_", env_file=".env", extra="ignore", hide_input_in_errors=True)

    db_admin_dsn: str = Field(default="postgresql://postgres@127.0.0.1:54329/postgres")
    db_name: str = "rada"
    db_listener_dsn: str = Field(default="postgresql://rada_listener@127.0.0.1:54329/rada")
    db_api_dsn: str = Field(default="postgresql://rada_api@127.0.0.1:54329/rada")
    db_worker_dsn: str = Field(default="postgresql://rada_worker@127.0.0.1:54329/rada")
    db_listener_statement_timeout_ms: int = 2000
    db_api_statement_timeout_ms: int = 5000
    db_worker_statement_timeout_ms: int = 60000
    db_dir: Path = ROOT / "db"

    listener_host: str = "0.0.0.0"
    listener_port: int = 5027
    listener_max_conn: int = 500
    listener_max_conn_per_ip: int = 20
    listener_handshake_seconds: float = 10.0
    listener_idle_seconds: float = 600.0
    listener_command_timeout: float = 60.0
    listener_command_ttl_hours: float = 24.0
    listener_tls_port: int | None = Field(default=None, ge=1, le=65535)
    """A second tracker port that speaks TLS; off unless this and both TLS file settings are set."""
    listener_tls_cert_file: Path | None = None
    listener_tls_key_file: Path | None = None

    sms_gateway: str = "fake"
    sms_sender_id: str | None = None
    sms_max_segments: int = 3
    sms_unit_cost_cents: int = 80
    sms_wording_guarded_writes: bool = False
    """Off until a change to a guarded wording reaches staff as a security alert; until then those stay the seed."""
    at_environment: Literal["sandbox", "production"] = "sandbox"
    at_username: str | None = None
    at_api_key: SecretStr | None = None

    geocoder: str = "fake"
    nominatim_url: str = "http://127.0.0.1:8080"
    geocoder_rate_per_second: float = 1.0
    geocoder_cache_ttl_seconds: float = Field(default=30 * 86400, gt=0, le=365 * 86400, allow_inf_nan=False)
    google_geocoding_api_key: SecretStr | None = None

    payment_sources: Annotated[list[str], NoDecode] = ["fake"]
    daraja_environment: Literal["sandbox", "production"] = "sandbox"
    daraja_consumer_key: SecretStr | None = None
    daraja_consumer_secret: SecretStr | None = None
    daraja_initiator_name: str | None = None
    daraja_security_credential: SecretStr | None = None
    daraja_ip_allowlist: str | None = None
    daraja_callback_base_url: str | None = None
    """Where Safaricom reaches the API, e.g. https://api.example.com. With `RADA_DARAJA_WEBHOOK_KEY` it builds every
    callback URL: the status queries send theirs, and `radactl adapters daraja-urls` prints the rest to register."""
    payments_max_amount_cents: int = 50_000_000

    push_gateway: str = "none"
    expo_access_token: SecretStr | None = None
    email_gateway: str = "fake"
    aws_region: str = "eu-west-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: SecretStr | None = None
    ses_sender_email: str | None = None
    ses_sender_name: str = "Rada"
    ses_max_retries: int = Field(default=3, ge=1, le=5)
    totp_verifier: str = "rfc6238"
    breached_password_checker: str = "fake"
    object_store: str = "disk"
    object_dir: Path = Path("/var/lib/rada/objects")
    """Installation photos; the API unit's `StateDirectory`, so only `rada` can read or write it."""
    object_timeout_seconds: float = 10.0

    @field_validator("payment_sources", "otp_on_screen_phones", "otp_on_screen_emails", mode="before")
    @classmethod
    def _split_csv(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("environment", mode="before")
    @classmethod
    def _normalise_environment(cls, value: object) -> object:
        """`environment` changes behaviour, not just labels: adapter selection refuses a fake breach checker
        and an in-process SMS cost meter when it is exactly "production". A capitalised or padded spelling is
        the obvious intent, so it is accepted; anything outside the closed set fails at start-up rather than
        silently behaving as development and disabling both guards."""
        return value.strip().lower() if isinstance(value, str) else value

    release: str | None = None
    environment: Literal["dev", "test", "test-drive", "staging", "production"] = "dev"
    log_level: str = "INFO"
    log_format: str = "json"
    sentry_dsn: str | None = None
    sentry_traces_sample_rate: float = 0.0
    pii_hash_key: SecretStr | None = None
    ops_host: str = "127.0.0.1"
    ops_port: int = 0
    healthchecks_ping_key: SecretStr | None = None
    healthchecks_base_url: str = "https://hc-ping.com"
    backup_dir: Path = Path("/var/backups/rada")
    backup_remote: str | None = None
    backup_age_recipient: str | None = None
    backup_keep_days: int = 30
    backup_pg_bin: Path | None = None
    drill_admin_dsn: str | None = None
    canary_imei: str | None = None
    canary_listener_host: str = "127.0.0.1"
    canary_listener_port: int = 5027
    canary_budget_seconds: float = 120.0

    otp_pepper: SecretStr | None = None
    otp_on_screen_phones: Annotated[tuple[str, ...], NoDecode] = ()
    """Legacy stopgap list of phones; kept for backward compatibility."""
    otp_on_screen_emails: Annotated[tuple[str, ...], NoDecode] = ()
    """Emails whose sign-in or step-up code also comes back in the send reply, for dev/testing without SES."""
    otp_on_screen_all: bool = False
    """STOPGAP for when email delivery is off: true makes every sign-in and step-up code come back in the reply,
    so the app shows it on screen. Keep false in production once AWS SES delivery is live.
    `RADA_OTP_ON_SCREEN_ALL`."""
    pin_max_wrong: int = Field(default=3, ge=1, le=10)
    """Wrong PINs in a row that lock PIN sign-in for the user (the user's notes of 2026-11-24 say 3)."""
    pin_lock_seconds: int = Field(default=900, ge=60, le=86400)
    """How long that lock lasts; an SMS code reset ends it early."""
    totp_key: SecretStr | None = None
    sms_webhook_secret: SecretStr | None = None
    daraja_webhook_key: SecretStr | None = None
    """Derives every Daraja callback's path secret. Unset, no Daraja callback route answers."""

    @field_validator("daraja_webhook_key")
    @classmethod
    def _daraja_webhook_key_shape(cls, value: SecretStr | None) -> SecretStr | None:
        raw = value.get_secret_value().strip() if value is not None else ""
        if raw and not _CLIENT_IP_SECRET.fullmatch(raw):
            raise ValueError("daraja_webhook_key is 32 to 256 of A-Z a-z 0-9 + / = _ . ~ -")
        return value

    api_trusted_proxies: list[str] = Field(default_factory=lambda: ["127.0.0.1", "::1"])

    @field_validator("api_trusted_proxies")
    @classmethod
    def _loopback_proxies_only(cls, value: list[str]) -> list[str]:
        """The API listens on loopback, so only local processes forward a client's address: Caddy and the web
        apps' server side. A remote entry here would let that host choose the address the rate limits key on."""
        for entry in value:
            try:
                loopback = ipaddress.ip_address(entry).is_loopback
            except ValueError:
                loopback = False
            if not loopback:
                raise ValueError("api_trusted_proxies takes loopback addresses only")
        return value

    api_client_ip_keys: SecretStr | None = None

    @field_validator("api_client_ip_keys")
    @classmethod
    def _client_ip_keys_parse(cls, value: SecretStr | None) -> SecretStr | None:
        client_ip_keys(value)
        return value

    api_body_max_bytes: int = 262144
    api_rate_limit_enabled: bool = True
    api_rate_limit_max_keys: int = 200000
    api_daily_budget_owner_user: int = 2000
    api_daily_budget_technician: int = 1000
    api_daily_budget_staff: int = 5000
    api_daily_budget_support_grant: int = 500
    api_daily_budget_live_reads: int = 10000
    api_host: Literal["127.0.0.1", "::1", "localhost"] = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_db_pool_max: int = Field(default=10, ge=2, le=32)
    api_shutdown_seconds: int = Field(default=10, ge=1, le=10)
    web_app_url: str | None = Field(
        default=None,
        max_length=60,
        pattern=r"^(https://[a-z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*$",
    )
    office_app_url: str | None = Field(
        default=None,
        max_length=60,
        pattern=r"^(https://[a-z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*$",
    )
    """The office web's address, which a staff user's first-password link opens. Unset, no link is sent."""
    map_style_url: str = Field(
        default="https://tiles.openfreemap.org/styles/liberty",
        max_length=200,
        pattern=r"^(https://[a-z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*$",
    )
    """The MapLibre style every client's live map draws on, handed out by `GET /live/map`, so every client can read
    it. It takes no query, fragment or userinfo, so no key can ride there; a path segment is the operator's to keep
    free of one. A keyed provider goes behind our own proxy."""
    db_reset_port: int = 54329
    allow_db_reset: bool = False

    worker_name: str | None = Field(default=None, pattern=r"^[A-Za-z0-9:_.-]{1,64}$")
    worker_db_pool_max: int = Field(default=8, ge=2, le=32)
    worker_shutdown_seconds: float = Field(default=10.0, gt=0, le=10, allow_inf_nan=False)
    worker_step_timeout_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_jobs_off: Annotated[list[str], NoDecode] = []
    worker_engine_interval_seconds: float = Field(default=10.0, gt=0, le=3600, allow_inf_nan=False)
    worker_engine_batch: int = Field(default=100, ge=1, le=500)
    worker_engine_concurrency: int = Field(default=4, ge=1, le=16)
    worker_engine_page: int = Field(default=500, ge=1, le=1000)
    worker_engine_vehicle_budget_seconds: float = Field(default=50.0, gt=0, le=600, allow_inf_nan=False)
    worker_rerun_interval_seconds: float = Field(default=60.0, gt=0, le=3600, allow_inf_nan=False)
    worker_rerun_batch: int = Field(default=50, ge=1, le=1000)
    worker_rerun_settle_seconds: int = Field(default=120, ge=0, le=3600)
    worker_rerun_day_budget_seconds: float = Field(default=60.0, gt=0, le=600, allow_inf_nan=False)
    worker_route_learning_budget_seconds: float = Field(default=600.0, gt=0, le=3600, allow_inf_nan=False)
    worker_sender_interval_seconds: float = Field(default=5.0, gt=0, le=3600, allow_inf_nan=False)
    worker_sender_batch: int = Field(default=4, ge=1, le=500)
    worker_sender_concurrency: int = Field(default=4, ge=1, le=16)
    worker_sender_lease_seconds: int = Field(default=120, ge=30, le=900)
    worker_sender_deadline_seconds: float = Field(default=70.0, gt=0, le=900, allow_inf_nan=False)
    worker_outbox_interval_seconds: float = Field(default=2.0, gt=0, le=3600, allow_inf_nan=False)
    worker_outbox_batch: int = Field(default=100, ge=1, le=1000)
    worker_outbox_max_attempts: int = Field(default=5, ge=1, le=1000)
    worker_security_notice_quiet_seconds: int = Field(default=900, ge=0, le=86400)
    worker_security_notice_always: Annotated[list[str], NoDecode] = ["sms_wording_changed"]
    """Rules told on every alert: never quieted."""
    worker_inbox_interval_seconds: float = Field(default=60.0, gt=0, le=3600, allow_inf_nan=False)
    worker_inbox_batch: int = Field(default=200, ge=1, le=1000)
    worker_inbox_sweep_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_inbox_sweep_batch: int = Field(default=100, ge=1, le=500)
    worker_invariants_interval_seconds: float = Field(default=900.0, gt=0, le=86400, allow_inf_nan=False)
    worker_billing_issue_interval_seconds: float = Field(default=900.0, gt=0, le=3600, allow_inf_nan=False)
    worker_billing_receipts_interval_seconds: float = Field(default=60.0, gt=0, le=3600, allow_inf_nan=False)
    worker_billing_reminders_interval_seconds: float = Field(default=1800.0, gt=0, le=3600, allow_inf_nan=False)
    worker_billing_invariants_interval_seconds: float = Field(default=900.0, gt=0, le=3600, allow_inf_nan=False)
    worker_billing_pull_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_payment_alerts_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_payment_alert_grace_seconds: int = Field(default=1800, ge=300, le=21600)
    worker_payment_alert_lookback_seconds: int = Field(default=43200, ge=3600, le=172800)
    worker_payment_alert_low_ratio: float = Field(default=0.5, ge=0.1, le=0.9)
    worker_tracker_silent_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    """How often `tracker_silent` runs. Its windows are staff data (`/staff/alert-rules`), read on every run."""
    worker_idle_at_terminus_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    """How often `idle_at_terminus` runs. Its thresholds are staff data (`/staff/alert-rules`), read by the job."""
    worker_notifications_sweep_interval_seconds: float = Field(default=60.0, gt=0, le=3600, allow_inf_nan=False)
    worker_sms_reservations_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_push_receipts_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_push_receipts_batch: int = Field(default=300, ge=1, le=1000)
    worker_sms_reservation_stale_seconds: int = Field(default=900, ge=60, le=86400)
    worker_stale_trips_interval_seconds: float = Field(default=3600.0, gt=0, le=86400, allow_inf_nan=False)
    worker_stale_trip_hours: int = Field(default=6, ge=1, le=720)
    worker_engine_behind_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_engine_behind_minutes: int = Field(default=30, ge=10, le=1440)
    """How long a vehicle's first position the trip engine has still to consume may wait before staff are texted."""
    worker_backlog_interval_seconds: float = Field(default=30.0, gt=0, le=3600, allow_inf_nan=False)
    worker_alerts_keep_days: int = Field(default=90, ge=7, le=730)
    worker_events_keep_days: int = Field(default=7, ge=1, le=365)
    worker_rejected_keep_days: int = Field(default=30, ge=1, le=365)
    worker_learned_visits_keep_days: int = Field(default=180, ge=30, le=730)
    worker_login_events_keep_days: int = Field(default=90, ge=30, le=730)
    worker_partitions_months_ahead: int = Field(default=3, ge=1, le=12)
    worker_positions_keep_months: int = Field(default=13, ge=1, le=120)
    worker_raw_positions_keep_months: int = Field(default=3, ge=1, le=120)

    @field_validator("worker_jobs_off", "worker_security_notice_always", mode="before")
    @classmethod
    def _split_jobs_off(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


_CLIENT_IP_KID = re.compile(r"[a-z0-9-]{1,32}")
_CLIENT_IP_SECRET = re.compile(r"[A-Za-z0-9+/=_.~-]{32,256}")


def client_ip_keys(value: SecretStr | None) -> dict[str, bytes]:
    """The keys the web apps' server side signs the browser's address with, `kid:secret` pairs separated by commas.
    The HMAC key is the secret's UTF-8 bytes as written. Empty is off. Errors name the rule, never the value."""
    raw = value.get_secret_value().strip() if value is not None else ""
    keys: dict[str, bytes] = {}
    for entry in raw.split(",") if raw else []:
        kid, colon, secret = entry.strip().partition(":")
        if not colon or not _CLIENT_IP_KID.fullmatch(kid):
            raise ValueError("api_client_ip_keys takes kid:secret pairs, a kid of a-z, 0-9 and - up to 32 long")
        if not _CLIENT_IP_SECRET.fullmatch(secret):
            raise ValueError("api_client_ip_keys secrets are 32 to 256 of A-Z a-z 0-9 + / = _ . ~ -")
        if kid in keys:
            raise ValueError("api_client_ip_keys names a kid twice")
        keys[kid] = secret.encode()
    if len(keys) > 4:
        raise ValueError("api_client_ip_keys holds at most 4 keys")
    return keys


@lru_cache
def settings() -> Settings:
    return Settings()
