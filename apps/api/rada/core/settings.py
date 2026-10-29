from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RADA_", env_file=".env", extra="ignore")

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

    sms_gateway: str = "fake"
    sms_sender_id: str | None = None
    sms_max_segments: int = 3
    sms_unit_cost_cents: int = 80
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
    daraja_status_result_url: str | None = None
    daraja_status_timeout_url: str | None = None
    payments_max_amount_cents: int = 50_000_000

    push_gateway: str = "none"
    totp_verifier: str = "rfc6238"
    breached_password_checker: str = "fake"

    @field_validator("payment_sources", mode="before")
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
    totp_key: SecretStr | None = None
    sms_webhook_secret: SecretStr | None = None
    api_trusted_proxies: list[str] = Field(default_factory=lambda: ["127.0.0.1", "::1"])
    api_body_max_bytes: int = 262144
    api_rate_limit_enabled: bool = True
    api_rate_limit_max_keys: int = 200000
    api_daily_budget_owner_user: int = 2000
    api_daily_budget_technician: int = 1000
    api_daily_budget_staff: int = 5000
    api_daily_budget_support_grant: int = 500
    api_host: Literal["127.0.0.1", "::1", "localhost"] = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_db_pool_max: int = Field(default=10, ge=2, le=32)
    api_shutdown_seconds: int = Field(default=10, ge=1, le=10)
    web_app_url: str | None = Field(
        default=None,
        max_length=60,
        pattern=r"^(https://[a-z0-9.-]+|http://(localhost|127\.0\.0\.1))(:[0-9]{1,5})?(/[A-Za-z0-9._~-]+)*$",
    )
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
    worker_sender_interval_seconds: float = Field(default=5.0, gt=0, le=3600, allow_inf_nan=False)
    worker_sender_batch: int = Field(default=4, ge=1, le=500)
    worker_sender_concurrency: int = Field(default=4, ge=1, le=16)
    worker_sender_lease_seconds: int = Field(default=120, ge=30, le=900)
    worker_sender_deadline_seconds: float = Field(default=70.0, gt=0, le=900, allow_inf_nan=False)
    worker_outbox_interval_seconds: float = Field(default=2.0, gt=0, le=3600, allow_inf_nan=False)
    worker_outbox_batch: int = Field(default=100, ge=1, le=1000)
    worker_outbox_max_attempts: int = Field(default=5, ge=1, le=1000)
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
    worker_notifications_sweep_interval_seconds: float = Field(default=60.0, gt=0, le=3600, allow_inf_nan=False)
    worker_sms_reservations_interval_seconds: float = Field(default=300.0, gt=0, le=3600, allow_inf_nan=False)
    worker_sms_reservation_stale_seconds: int = Field(default=900, ge=60, le=86400)
    worker_stale_trips_interval_seconds: float = Field(default=3600.0, gt=0, le=86400, allow_inf_nan=False)
    worker_stale_trip_hours: int = Field(default=6, ge=1, le=720)
    worker_backlog_interval_seconds: float = Field(default=30.0, gt=0, le=3600, allow_inf_nan=False)
    worker_alerts_keep_days: int = Field(default=90, ge=7, le=730)
    worker_events_keep_days: int = Field(default=7, ge=1, le=365)
    worker_rejected_keep_days: int = Field(default=30, ge=1, le=365)
    worker_learned_visits_keep_days: int = Field(default=180, ge=30, le=730)
    worker_login_events_keep_days: int = Field(default=90, ge=30, le=730)
    worker_partitions_months_ahead: int = Field(default=3, ge=1, le=12)
    worker_positions_keep_months: int = Field(default=13, ge=1, le=120)
    worker_raw_positions_keep_months: int = Field(default=3, ge=1, le=120)

    @field_validator("worker_jobs_off", mode="before")
    @classmethod
    def _split_jobs_off(cls, value: object) -> object:
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value


@lru_cache
def settings() -> Settings:
    return Settings()
