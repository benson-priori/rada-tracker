import base64
import io
import re
import subprocess

import pytest
from dotenv import dotenv_values

from rada.core.settings import Settings
from rada.ops import drills, env_check
from rada.ops.cli import main
from tests.ops.conftest import REPO

PW = "Aa1Bb2Cc3Dd4Ee5Ff6"
TOTP_KEY = base64.b64encode(bytes(range(32))).decode()
REMOTE_DSN = "postgresql://doadmin:{pw}@db.example:25060/{db}?sslmode=verify-full&sslrootcert=/etc/rada/do-ca.crt"
NOT_IN_THE_ENV_FILE = {
    "RADA_DB_BACKUP_DSN",
    "RADA_DEPLOY_BASE",
    "RADA_DEPLOY_ENV_FILE",
    "RADA_SYSTEMD_DIR",
    "RADA_EGRESS_HELPER",
    "RADA_TAILSCALE_FIREWALL_TRIAL",
    "RADA_NGINX_CONF_DIR",
    "RADA_ACME_ROOT",
    "RADA_API_BASE_URL",
    "RADA_WEB_ORIGIN",
    "RADA_SESSION_KEY",
    "RADA_CLIENT_IP_KEY_ID",
    "RADA_CLIENT_IP_KEY",
    "RADA_CLIENT_IP_SOURCE",
}


def dsn(user: str, db: str = "rada", host: str = "127.0.0.1", query: str = "", pw: str = PW) -> str:
    return f"postgresql://{user}:{pw}@{host}:5432/{db}{query}"


GOOD = {
    "RADA_DB_ADMIN_DSN": dsn("rada_admin", "postgres"),
    "RADA_DB_OWNER_DSN": dsn("rada_admin"),
    "RADA_DB_LISTENER_DSN": dsn("rada_listener"),
    "RADA_DB_API_DSN": dsn("rada_api"),
    "RADA_DB_WORKER_DSN": dsn("rada_worker"),
    "RADA_ENVIRONMENT": "test-drive",
    "RADA_UNITS": "rada-listener",
}


def text(**changes: str | None) -> str:
    merged = {**GOOD, **changes}
    return "".join(f"{key}={value}\n" for key, value in merged.items() if value is not None)


def faults(**changes: str | None) -> list[str]:
    return [str(fault) for fault in env_check.check_text(text(**changes))]


def test_a_good_listener_host_has_no_faults():
    assert faults() == []


def test_env_example_is_read_the_same_everywhere_and_names_only_keys_rada_reads():
    example = (REPO / "deploy" / "env.example").read_text(encoding="utf-8")
    found = env_check.check_text(example)
    assert found and all(fault.problem.startswith("is required by") for fault in found), found


def env_set(text: str, values: dict[str, str]) -> str:
    """What `local-postgres.sh`'s env_set does: replace the key's line, or append it."""
    left = dict(values)
    lines = [f"{key}={left.pop(key)}" if (key := line.split("=", 1)[0]) in left else line for line in text.splitlines()]
    return "\n".join([*lines, *(f"{key}={value}" for key, value in left.items())]) + "\n"


def test_the_first_test_drive_env_passes():
    """`first-test-drive.md` step 2's settings on a copy of env.example, then `local-postgres.sh`'s lines."""
    example = (REPO / "deploy" / "env.example").read_text(encoding="utf-8")
    drive = {
        "RADA_BOOTSTRAP_PROFILE": "minimal",
        "RADA_LOCAL_POSTGRES": "1",
        "RADA_SOURCE_DIR": "/root/rada-src",
        "RADA_UNITS": "rada-listener",
        "RADA_LEGACY_UNIT": "fmb-listener",
        "RADA_LOG_FORMAT": "json",
        "RADA_ENVIRONMENT": "test-drive",
        "RADA_BACKUP_PG_BIN": "/usr/lib/postgresql/16/bin",
        **{key: value for key, value in GOOD.items() if key.startswith("RADA_DB_")},
    }
    assert env_check.check_text(env_set(example, drive)) == []


AT_SANDBOX = {
    "RADA_ENVIRONMENT": "production",
    "RADA_SMS_GATEWAY": "africastalking",
    "RADA_AT_ENVIRONMENT": "sandbox",
    "RADA_AT_USERNAME": "sandbox",
    "RADA_AT_API_KEY": "not-a-real-key",
    "RADA_SMS_SENDER_ID": "",
}


def test_production_on_the_africas_talking_sandbox_without_a_sender_id_passes():
    """The first deploy: the user has only AT sandbox access, so no sender ID until the live account."""
    assert faults(**AT_SANDBOX) == []


def test_every_rada_key_the_deploy_tree_reads_is_known():
    read = {
        key
        for path in (REPO / "deploy").rglob("*")
        if path.is_file()
        for key in re.findall(r"\bRADA_[A-Z0-9_]*[A-Z0-9]\b", path.read_text(encoding="utf-8", errors="replace"))
    }
    assert read - env_check.known_keys() - NOT_IN_THE_ENV_FILE == set()


def test_the_unit_and_timer_tables_match_the_systemd_files():
    systemd = REPO / "deploy" / "systemd"
    timers = {path.name for path in systemd.glob("*.timer")}
    services = {path.stem for path in systemd.glob("*.service")} - {name.removesuffix(".timer") for name in timers}
    assert set(env_check.TIMERS) == timers
    assert set(env_check.UNITS) == services


ACCEPTED = {
    "RADA_DRILL_ADMIN_DSN": "'" + REMOTE_DSN.format(pw=PW, db="defaultdb") + "'",
    "RADA_TOTP_KEY": TOTP_KEY,
    "RADA_SMS_SENDER_ID": "'Rada Fleet'",
    "RADA_UPSTREAM_DNS": "67.207.67.2,67.207.67.3",
    "RADA_REPO": "git@github.com:priori-tech/rada.git",
}


def test_an_accepted_value_reads_the_same_in_pydantic_and_bash(bash, tmp_path):
    """systemd's EnvironmentFile cannot run here; it strips single quotes and takes the rest literally, as bash
    does, which is why the accepted forms are a plain word or single quotes with no escapes."""
    lines = "".join(f"{key}={raw}\n" for key, raw in ACCEPTED.items())
    values, found = env_check.parse(lines)
    assert found == []
    assert values == dotenv_values(stream=io.StringIO(lines))
    env_file = tmp_path / "env"
    env_file.write_bytes(lines.encode())
    script = 'set -a; . "$1"; set +a; ' + "; ".join(f'printf "%s\\n" "${key}"' for key in ACCEPTED)
    r = subprocess.run([bash, "-c", script, "read", env_file.as_posix()], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == list(values.values())


@pytest.mark.parametrize(
    ("line", "where"),
    [
        ("RADA_DRILL_ADMIN_DSN=" + REMOTE_DSN.format(pw=PW, db="defaultdb"), "RADA_DRILL_ADMIN_DSN"),
        ("RADA_SMS_SENDER_ID=Rada Fleet", "RADA_SMS_SENDER_ID"),
        ('RADA_SMS_SENDER_ID="Rada"', "RADA_SMS_SENDER_ID"),
        ("RADA_OTP_PEPPER='abc$def0123456789'", "RADA_OTP_PEPPER"),
        ("RADA_OTP_PEPPER='abc\\def0123456789'", "RADA_OTP_PEPPER"),
        ("RADA_LOG_LEVEL=INFO # comment", "RADA_LOG_LEVEL"),
        ("RADA_LOG_LEVEL=~/x", "RADA_LOG_LEVEL"),
        ("export RADA_LOG_LEVEL=INFO", "line 8"),
        ("RADA_LOG_LEVEL = INFO", "line 8"),
    ],
)
def test_a_value_bash_systemd_and_pydantic_would_read_differently_is_refused(line, where):
    found = env_check.check_text(text() + line + "\n")
    assert [fault.where for fault in found] == [where]


def test_a_carriage_return_and_a_repeated_key_are_named():
    found = faults(RADA_ENVIRONMENT="test-drive\r")
    assert found == ["line 6: ends in a carriage return; save the file with LF line endings"]
    found = env_check.check_text(text() + "RADA_UNITS=rada-listener\n")
    assert [str(fault) for fault in found] == ["RADA_UNITS: is set on lines 7 and 8; keep one"]


def test_an_unknown_rada_key_is_named_and_other_prefixes_are_left_alone():
    found = faults(RADA_DB_API_DNS=dsn("rada_api"), GRAFANA_REMOTE_WRITE_USER="12345")
    assert found == ["RADA_DB_API_DNS: is not a key Rada reads; a misspelt key leaves its default in force"]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"RADA_DB_ADMIN_DSN": None}, ["RADA_DB_ADMIN_DSN: is required by deploy.sh"]),
        ({"RADA_ENVIRONMENT": None}, ["RADA_ENVIRONMENT: is required by deploy.sh"]),
        ({"RADA_DB_LISTENER_DSN": ""}, ["RADA_DB_LISTENER_DSN: is required by rada-listener"]),
        ({"RADA_UNITS": None, "RADA_DB_LISTENER_DSN": None}, ["RADA_DB_LISTENER_DSN: is required by rada-listener"]),
        (
            {"RADA_UNITS": "'rada-listener rada-api'"},
            [
                "RADA_OTP_PEPPER: is required by rada-api",
                "RADA_WEB_APP_URL: is required by rada-api",
            ],
        ),
        (
            {"RADA_TIMERS": "rada-backup.timer"},
            [
                "RADA_BACKUP_REMOTE: is required by rada-backup.timer",
                "RADA_BACKUP_AGE_RECIPIENT: is required by rada-backup.timer",
                "RADA_HEALTHCHECKS_PING_KEY: is required by rada-backup.timer",
            ],
        ),
        (
            {"RADA_TIMERS": "'rada-sms-budget.timer rada-canary.timer'", "RADA_HEALTHCHECKS_PING_KEY": PW},
            ["RADA_CANARY_IMEI: is required by rada-canary.timer"],
        ),
    ],
)
def test_each_unit_and_timer_needs_its_keys(changes, expected):
    assert faults(**changes) == expected


def test_a_unit_or_timer_rada_does_not_have_is_named_without_its_value():
    found = faults(RADA_UNITS="rada-lisener", RADA_TIMERS="rada-backup")
    assert [fault.split(":")[0] for fault in found] == ["RADA_UNITS", "RADA_TIMERS"]
    assert not any("rada-lisener" in fault or "rada-backup " in fault for fault in found)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"RADA_DB_API_DSN": dsn("rada_worker")}, "RADA_DB_API_DSN: must log in as rada_api"),
        ({"RADA_DB_API_DSN": "postgresql://rada_api@127.0.0.1:5432/rada"}, "RADA_DB_API_DSN: has no password"),
        (
            {"RADA_DB_WORKER_DSN": dsn("rada_worker", "defaultdb")},
            "RADA_DB_WORKER_DSN: must name the database in RADA_DB_NAME",
        ),
        (
            {"RADA_DB_OWNER_DSN": dsn("doadmin", host="db.example")},
            "RADA_DB_OWNER_DSN: reaches a remote host without sslmode=verify-full",
        ),
        (
            {"RADA_DB_OWNER_DSN": "'" + dsn("doadmin", host="db.example", query="?sslmode=require") + "'"},
            "RADA_DB_OWNER_DSN: reaches a remote host without sslmode=verify-full",
        ),
        (
            {"RADA_DB_ADMIN_DSN": "mysql://root:pw@127.0.0.1/rada"},
            "RADA_DB_ADMIN_DSN: is not a postgresql:// URL with a host",
        ),
        (
            {"RADA_DB_LISTENER_DSN": "postgresql://rada_listener:pw@127.0.0.1:port/rada"},
            "RADA_DB_LISTENER_DSN: is not a postgresql:// URL",
        ),
    ],
)
def test_a_dsn_is_judged_by_its_role_password_database_and_tls(changes, expected):
    assert faults(**changes) == [expected]


def test_a_managed_cluster_dsn_in_single_quotes_passes():
    assert (
        faults(
            RADA_DB_ADMIN_DSN="'" + REMOTE_DSN.format(pw=PW, db="defaultdb") + "'",
            RADA_DB_OWNER_DSN="'" + REMOTE_DSN.format(pw=PW, db="rada") + "'",
        )
        == []
    )


def test_an_invalid_value_is_named_and_every_other_check_still_runs():
    found = faults(RADA_LISTENER_PORT="abc", RADA_API_TRUSTED_PROXIES="127.0.0.1", RADA_DB_API_DSN=dsn("rada_worker"))
    assert {fault.split(": ")[0] for fault in found} == {
        "RADA_LISTENER_PORT",
        "RADA_API_TRUSTED_PROXIES",
        "RADA_DB_API_DSN",
    }
    assert any(fault.startswith("RADA_LISTENER_PORT: is invalid: Input should be a valid integer") for fault in found)
    assert "RADA_API_TRUSTED_PROXIES: is invalid: not valid JSON" in found
    assert "RADA_DB_API_DSN: must log in as rada_api" in found


def test_an_invalid_value_is_not_judged_again_at_its_default():
    found = faults(RADA_ENVIRONMENT="prod")
    assert len(found) == 1 and found[0].startswith("RADA_ENVIRONMENT: is invalid: Input should be")


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"RADA_ENVIRONMENT": "dev"}, "RADA_ENVIRONMENT: dev and test are for a laptop and CI, not a host"),
        (
            {"RADA_ALLOW_DB_RESET": "true"},
            "RADA_ALLOW_DB_RESET: lets `radactl db reset` drop a database on any port",
        ),
        (
            {"RADA_OPS_PORT": "9101"},
            "RADA_OPS_PORT: is set by each unit, which ignores this file's value; remove it",
        ),
        (
            {"RADA_BACKUP_REMOTE": "spaces:rada-backups"},
            "RADA_BACKUP_AGE_RECIPIENT: is required when RADA_BACKUP_REMOTE is set",
        ),
        (
            {"RADA_SENTRY_DSN": "https://abc123@o1.ingest.sentry.io/1"},
            "RADA_PII_HASH_KEY: is required when RADA_SENTRY_DSN is set; it keys the PII hashes",
        ),
        (
            {"RADA_CANARY_IMEI": "354002395635202"},
            "RADA_CANARY_IMEI: must be a test IMEI (GSMA reporting body 00), never a real tracker's",
        ),
        (
            {"RADA_CANARY_IMEI": "001000000000018"},
            "RADA_CANARY_IMEI: must be 15 digits with a valid check digit",
        ),
    ],
)
def test_a_setting_that_is_wrong_on_a_host_is_named(changes, expected):
    assert faults(**changes) == [expected]


def test_the_api_secrets_follow_the_apis_own_rules():
    api = {"RADA_UNITS": "'rada-listener rada-api'", "RADA_WEB_APP_URL": "https://app.rada.example"}
    assert faults(**api, RADA_OTP_PEPPER=PW) == []
    assert faults(**api, RADA_OTP_PEPPER=PW, RADA_TOTP_KEY=TOTP_KEY) == []
    assert faults(**api, RADA_OTP_PEPPER="short123", RADA_TOTP_KEY="nothex") == [
        "RADA_OTP_PEPPER: must be at least 16 characters",
        "RADA_TOTP_KEY: must decode to 32 bytes (base64 or hex)",
    ]


@pytest.mark.parametrize("url", ["http://app.rada.example", "https://app.rada.example/", "ftp://app.rada.example"])
def test_the_invite_link_base_is_https_with_no_trailing_slash(url):
    api = {"RADA_UNITS": "'rada-listener rada-api'", "RADA_OTP_PEPPER": PW, "RADA_TOTP_KEY": TOTP_KEY}
    (found,) = faults(**api, RADA_WEB_APP_URL=url)
    assert found.startswith("RADA_WEB_APP_URL: is invalid")


@pytest.mark.parametrize("key", ["RADA_WEB_APP_URL", "RADA_OFFICE_APP_URL", "RADA_MAP_STYLE_URL"])
def test_a_local_http_address_the_settings_allow_is_refused_on_a_host(key):
    api = {
        "RADA_UNITS": "'rada-listener rada-api'",
        "RADA_OTP_PEPPER": PW,
        "RADA_TOTP_KEY": TOTP_KEY,
        "RADA_WEB_APP_URL": "https://app.rada.example",
    }
    assert faults(**api) == []
    assert faults(**api | {key: "http://localhost:8080/styles/dev"}) == [
        f"{key}: must be https on a host; a local http address is for a laptop"
    ]


def test_adapter_selection_is_checked_only_when_a_unit_composes_adapters():
    sms = {"RADA_SMS_GATEWAY": "africastalking"}
    assert faults(**sms) == []
    found = faults(**sms, RADA_UNITS="'rada-listener rada-worker'")
    assert found == [
        "adapters: missing_setting: RADA_AT_USERNAME and RADA_AT_API_KEY are required when "
        "RADA_SMS_GATEWAY=africastalking"
    ]
    production = {"RADA_UNITS": "rada-worker", "RADA_ENVIRONMENT": "production", "RADA_PAYMENT_SOURCES": "none"}
    fakes = {"fake_geocoder_in_production", "fake_breach_checker_in_production"}
    found = faults(**production)
    assert len(found) == 1 and found[0].split(":")[1].strip() in fakes
    found = faults(**production, RADA_GEOCODER="none") + faults(**production, RADA_BREACHED_PASSWORD_CHECKER="hibp")
    assert {fault.split(":")[1].strip() for fault in found} == fakes
    assert faults(**production, RADA_GEOCODER="none", RADA_BREACHED_PASSWORD_CHECKER="hibp") == []
    fixed = {**production, "RADA_GEOCODER": "none", "RADA_BREACHED_PASSWORD_CHECKER": "hibp"}
    found = faults(**{**fixed, "RADA_PAYMENT_SOURCES": "fake"})
    assert [fault.split(":")[1].strip() for fault in found] == ["fake_payment_source_in_production"]


@pytest.mark.parametrize(
    ("setting", "code"),
    [
        ({"RADA_WORKER_STEP_TIMEOUT_SECONDS": "10"}, "places_lookup_exceeds_step_timeout"),
        ({"RADA_WORKER_SENDER_BATCH": "500"}, "sender_claim_exceeds_lease"),
        ({"RADA_WORKER_ENGINE_VEHICLE_BUDGET_SECONDS": "60"}, "engine_vehicle_budget_exceeds_step_timeout"),
    ],
)
def test_the_workers_own_start_up_rules_are_checked_by_code_without_the_values(setting, code):
    worker = {"RADA_UNITS": "'rada-listener rada-worker'"}
    assert faults(**worker) == []
    assert faults(**worker, **setting) == [
        f"worker: {code}: the worker refuses to start with these RADA_WORKER_* values"
    ]
    assert faults(**setting) == []


SHORT = {
    "RADA_SMS_GATEWAY": "Xy7Kq2Wm",
    "RADA_ENVIRONMENT": "Pq3Lm8Zx",
    "RADA_LISTENER_PORT": "Rt5Vb9Nc",
    "RADA_TIMERS": "Hj4Kd7Fs",
}


def secret(n: int) -> str:
    return f"Zq8sEcReT{n:02d}vAlUe0123456789"


def test_no_value_is_ever_printed(tmp_path, capsys):
    hostile = {
        **SHORT,
        "RADA_UNITS": "rada-worker",
        "RADA_DB_API_DSN": f"postgresql://rada_worker:{secret(1)}@db.example:25060/defaultdb",
        "RADA_API_TRUSTED_PROXIES": secret(2),
        "RADA_TYPO_KEY": secret(3),
        "RADA_OTP_PEPPER": f"'{secret(4)}$'",
        "RADA_GEOCODER": secret(5),
        "RADA_DB_OWNER_DSN": f"postgresql://doadmin:{secret(6)}@db.example:25060/rada",
        "RADA_NOMINATIM_URL": f"https://user:{secret(7)}@10.0.0.1/",
    }
    env_file = tmp_path / "env"
    env_file.write_bytes(text(**hostile).encode())
    assert main(["ops", "env-check", "--file", str(env_file)]) == 1
    out = capsys.readouterr()
    printed = out.out + out.err
    assert "FAIL RADA_DB_API_DSN" in printed and "FAIL RADA_TYPO_KEY" in printed
    for value in [*SHORT.values(), *(secret(n) for n in range(1, 8)), PW]:
        assert value not in printed


def test_the_command_exits_0_on_a_good_file_and_1_on_a_missing_one(tmp_path, capsys):
    env_file = tmp_path / "env"
    env_file.write_bytes(text().encode())
    assert main(["ops", "env-check", "--file", str(env_file)]) == 0
    assert capsys.readouterr().out.strip().endswith(": ok")
    assert main(["ops", "env-check", "--file", str(tmp_path / "absent")]) == 1
    assert "does not exist" in capsys.readouterr().out


async def test_a_backup_is_never_uploaded_unencrypted(tmp_path):
    s = Settings(
        backup_remote="spaces:rada-backups", backup_age_recipient=None, healthchecks_ping_key=None, _env_file=None
    )
    with pytest.raises(RuntimeError, match="RADA_BACKUP_AGE_RECIPIENT is required when RADA_BACKUP_REMOTE is set"):
        await drills.backup(s, out_dir=tmp_path, label="plain")
    assert list(tmp_path.iterdir()) == []
