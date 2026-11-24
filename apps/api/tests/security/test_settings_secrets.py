"""Secrets hygiene. Enforces REVIEW R6.1, R6.2 and the gitleaks rules in .gitleaks.toml.

The secret-shaped samples below are assembled from parts so that this file does not itself contain a literal
that `test_no_secret_literals_in_owned_code` would have to exempt.
"""

import re
import shutil
import subprocess
import tomllib
import typing
from pathlib import Path

import pytest
from pydantic import SecretStr

from rada.core.settings import Settings

ROOT = Path(__file__).resolve().parents[4]
SECRET_NAME = re.compile(r"(secret|token|password|passkey|api_key|apikey|pepper|credential|ping_key|_key$)", re.I)
NOT_A_SECRET = frozenset({"breached_password_checker"})
SESSION_DOCS = re.compile(
    r"docs/(handoffs|reviews)/"
    r"|apps/frontend/docs/(reviews/|HANDOFF-|CHECKPOINT-|REMAINING-SPRINTS\.md$|(SPRINT-\d+-)?VERIFICATION\.md$)"
    r"|apps/frontend/apps/web/[^/]+/AGENTS\.md$"
    r"|apps/frontend/frontend\.zip$"
)
HEX32 = "0123456789abcdef" * 2


def secret_fields() -> list[str]:
    out = []
    for name, field in Settings.model_fields.items():
        if SecretStr in typing.get_args(field.annotation) or field.annotation is SecretStr:
            out.append(name)
    return sorted(out)


def test_every_secret_setting_is_a_secretstr_with_no_default():
    assert secret_fields(), "no SecretStr settings found"
    for name in secret_fields():
        assert Settings.model_fields[name].default is None, f"{name} has a default"


def test_secret_shaped_names_are_secretstr_or_documented_selectors():
    suspicious = [
        name
        for name, field in Settings.model_fields.items()
        if SECRET_NAME.search(name)
        and name not in secret_fields()
        and name not in NOT_A_SECRET
        and not name.endswith("_dsn")
    ]
    assert suspicious == [], f"secret-shaped settings that are not SecretStr: {suspicious}"


def test_dsn_defaults_carry_no_password():
    for name, field in Settings.model_fields.items():
        if name.endswith("_dsn") and isinstance(field.default, str):
            assert not re.search(r"://[^:@/]+:[^@/]+@", field.default), name


def env_example() -> dict[str, str]:
    text = (ROOT / "deploy" / "env.example").read_text(encoding="utf-8")
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line and not line.lstrip().startswith("#"))


def test_env_example_never_carries_a_value_for_a_secret():
    for key, value in env_example().items():
        name = key.removeprefix("RADA_").lower()
        if SECRET_NAME.search(name) and name not in NOT_A_SECRET:
            assert value.strip() == "", f"{key} has a value in env.example"


def missing_from_env_example() -> list[str]:
    present = env_example()
    return sorted(f"RADA_{name.upper()}" for name in secret_fields() if f"RADA_{name.upper()}" not in present)


def test_env_example_lists_every_secret_setting():
    """Every secret the code reads must be named in the deployment template, because that template is the
    checklist the droplet bootstrap and the break-glass kit follow: a secret absent there is a secret nobody
    sets, and `RADA_OTP_PEPPER` and `RADA_TOTP_KEY` stop the API from starting.

    Ops completed the template on 2026-10-17, so the transitional xfail is gone. The marker used to compute
    its own condition from the file, which let ops land without me; keeping that now would be wrong, because a
    line disappearing again would silently turn this back into an expected failure instead of failing.
    """
    assert missing_from_env_example() == []


def test_env_files_are_ignored():
    assert ".env" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def gitleaks_rules() -> dict[str, re.Pattern[str]]:
    cfg = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    return {r["id"]: re.compile(r["regex"]) for r in cfg["rules"]}


@pytest.mark.parametrize(
    "rule,sample",
    [
        ("rada-env-secret", "RADA_OTP_PEPPER=" + "supersecretvalue123"),
        ("rada-env-secret", "RADA_TOTP_KEY=" + "A" * 43 + "="),
        ("rada-env-secret", "RADA_DARAJA_SECURITY_CREDENTIAL=" + "abcdefghijklmnop"),
        ("rada-session-token", "rada_at_" + "a" * 43),
        ("rada-session-token", "rada_rt_" + "b" * 43),
        ("rada-session-token", "rada_ds_" + "c" * 43),
        ("rada-sentry-dsn", "https://" + HEX32 + "@" + "o123.ingest.us." + "sentry" + ".io/456"),
        ("rada-digitalocean-token", "dop_" + "v1_" + "0" * 64),
        ("rada-postgres-dsn-with-password", "postgresql://" + "rada_api" + ":" + "hunter22" + "@db.example:5432/rada"),
        ("rada-daraja-credential", "DARAJA_CONSUMER_SECRET = '" + "abcdefghijklmnopqrstuvwxyz0123" + "'"),
        ("rada-africastalking-key", "africastalking_api_key: " + HEX32),
    ],
)
def test_gitleaks_rule_catches_sample(rule, sample):
    rules = gitleaks_rules()
    assert rule in rules
    assert rules[rule].search(sample), f"{rule} does not match the sample"


def allowlisted(secret: str) -> bool:
    cfg = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    return any(re.search(regex, secret) for regex in cfg["allowlist"]["regexes"])


def test_the_allowlist_excuses_the_bash_password_placeholder_and_never_a_literal_password():
    rule = gitleaks_rules()["rada-postgres-dsn-with-password"]
    script = (ROOT / "deploy" / "local-postgres.sh").read_text(encoding="utf-8")
    placeholders = [m.group() for m in rule.finditer(script) if "${PW[" in m.group()]
    literal = rule.search("postgresql://" + "rada_admin" + ":" + "hunter22" + "@127.0.0.1:5433/rada")
    assert len(placeholders) == 5 and all(allowlisted(p) for p in placeholders)
    assert literal and not allowlisted(literal.group())


def test_gitleaks_allowlist_does_not_cover_source_dirs():
    cfg = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    for path in cfg["allowlist"]["paths"]:
        assert not path.startswith(("apps/api/rada", "rada", "apps/api/tests", "tests")), path


def test_gitleaksignore_excuses_only_single_findings():
    lines = (ROOT / ".gitleaksignore").read_text(encoding="utf-8").splitlines()
    entries = [line for line in lines if line.strip() and not line.startswith("#")]
    assert entries
    for entry in entries:
        assert re.fullmatch(r"[0-9a-f]{40}:[\w./-]+:[a-z0-9-]+:\d+", entry), entry


def git(*args: str) -> list[str]:
    run = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True)
    return run.stdout.splitlines()


def test_session_docs_stay_on_the_device():
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    assert [path for path in git("ls-files") if SESSION_DOCS.match(path)] == []
    samples = [
        "docs/handoffs/BOARD.md",
        "docs/reviews/2026-11-01-security.md",
        "apps/frontend/docs/reviews/2026-11-01-security.md",
        "apps/frontend/docs/HANDOFF-2026-11-01.md",
        "apps/frontend/docs/CHECKPOINT-2026-11-01.md",
        "apps/frontend/docs/REMAINING-SPRINTS.md",
        "apps/frontend/docs/VERIFICATION.md",
        "apps/frontend/docs/SPRINT-07-VERIFICATION.md",
        "apps/frontend/apps/web/owner/AGENTS.md",
        "apps/frontend/frontend.zip",
    ]
    assert all(SESSION_DOCS.match(path) for path in samples)
    assert git("check-ignore", "--no-index", *samples) == samples


def test_no_secret_literals_in_owned_code():
    rules = gitleaks_rules()
    api = ROOT / "apps" / "api"
    owned = [
        api / "rada" / "identity",
        api / "rada" / "api" / "security",
        api / "rada" / "security",
        api / "tests" / "security",
        api / "tests" / "identity",
    ]
    hits = []
    for base in owned:
        for path in base.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for rule, rx in rules.items():
                if rx.search(text):
                    hits.append(f"{path.relative_to(ROOT)}: {rule}")
    assert hits == []
