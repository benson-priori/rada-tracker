import argparse
import secrets

import pytest

from rada.adapters import cli
from rada.adapters.breach.fake import FakeBreachedPasswordChecker
from rada.adapters.errors import HealthResult
from rada.adapters.payments.daraja import c2b_path_secret, status_path_secret
from rada.core.settings import Settings
from tests.adapters.stub_db import StubDb


def args(timeout: float = 10.0) -> argparse.Namespace:
    return argparse.Namespace(timeout=timeout, database=False)


IN_MEMORY = Settings(object_store="memory", _env_file=None)


STATUS = {
    "spent_cents": 0,
    "budget_cents": 50_000,
    "messages": 0,
    "message_cap": 500,
    "refused": 0,
    "notice_share_pct": 70,
    "otp_spent_cents": 0,
    "otp_messages": 0,
    "otp_share_pct": 80,
    "security_reserve_pct": 5,
    "security_reserve_cents": 2500,
    "security_reserve_messages": 25,
}


def test_selected_adapters_covers_every_port():
    names = {getattr(a, "name", type(a).__name__) for a in cli.selected_adapters(Settings(_env_file=None))}
    assert names == {"fake", "none", "rfc6238", "objects-disk"}
    assert len(cli.selected_adapters(Settings(_env_file=None))) == 7


async def test_run_checks_reports_one_result_per_adapter():
    results = await cli.run_checks(IN_MEMORY, connect=None)
    assert len(results) == 7 and all(r.ok for r in results)
    assert "objects-memory" in {r.adapter for r in results}


async def test_with_a_database_the_check_covers_the_durable_meter_and_the_place_cache():
    db = StubDb({"alerts.sms_budget_status": STATUS})

    async def connect(settings, timeout):
        return db

    results = await cli.run_checks(Settings(_env_file=None), connect=connect)
    by_name = {r.adapter: r for r in results}
    assert by_name["pg_meter"].ok and "notices up to 70%" in by_name["pg_meter"].detail
    assert sorted(fn for fn, _ in db.calls) == ["alerts.sms_budget_status", "fleet.place_cache_get"]
    assert db.closed


async def test_an_unreachable_database_is_one_failed_line_and_the_rest_still_report():
    async def refuse(settings, timeout):
        raise ConnectionRefusedError("[Errno 10061] secret-free but noisy")

    results = await cli.run_checks(IN_MEMORY, connect=refuse)
    assert len(results) == 8 and sum(not r.ok for r in results) == 1
    assert results[-1].adapter == "database" and results[-1].detail.endswith("ConnectionRefusedError")


def test_check_skips_the_database_when_asked():
    parser = argparse.ArgumentParser()
    cli.add_adapter_commands(parser.add_subparsers(dest="group"))
    assert parser.parse_args(["adapters", "check"]).database is True
    assert parser.parse_args(["adapters", "check", "--no-database"]).database is False


def test_check_exits_zero_when_every_adapter_is_healthy(monkeypatch, capsys):
    monkeypatch.setattr(cli, "settings", lambda: IN_MEMORY)
    assert cli.cmd_adapters_check(args()) == 0
    out = capsys.readouterr().out
    assert out.count("ok  ") == 7 and "FAIL" not in out


def test_a_photo_folder_that_is_missing_fails_the_check_and_is_not_created(monkeypatch, capsys, tmp_path):
    """The runbook runs this as root, so a folder it made would be root's and lock the API out."""
    missing = tmp_path / "objects"
    monkeypatch.setattr(cli, "settings", lambda: Settings(object_dir=missing, _env_file=None))
    assert cli.cmd_adapters_check(args()) == 1
    assert "FAIL objects-disk" in capsys.readouterr().out
    assert not missing.exists()


def test_check_exits_one_and_names_the_adapter_when_one_is_unhealthy(monkeypatch, capsys):
    async def one_sick(settings, timeout=10.0, *, connect=None):
        return [HealthResult(True, "fake", "", 1), HealthResult(False, "hibp", "connect_failed", 2)]

    monkeypatch.setattr(cli, "run_checks", one_sick)
    assert cli.cmd_adapters_check(args()) == 1
    out = capsys.readouterr().out
    assert "FAIL hibp" in out and "connect_failed" in out


def test_a_misconfiguration_is_reported_not_raised_as_a_traceback(monkeypatch, capsys):
    """This command is what an operator runs to diagnose configuration, so it must survive a bad one."""
    monkeypatch.setattr(
        cli,
        "settings",
        lambda: Settings(environment="production", geocoder="none", payment_sources=["none"], _env_file=None),
    )
    assert cli.cmd_adapters_check(args()) == 1
    captured = capsys.readouterr()
    assert "FAIL selection" in captured.err
    assert "fake_breach_checker_in_production" in captured.err and "hibp" in captured.err


def test_format_result_shows_state_name_latency_and_detail():
    assert cli.format_result(HealthResult(True, "fake", "", 0)).startswith("ok  ")
    line = cli.format_result(HealthResult(False, "nominatim", "data updated 2026-10-15", 12))
    assert line.startswith("FAIL") and "nominatim" in line and "12 ms" in line and "data updated" in line
    assert "-" in cli.format_result(HealthResult(True, "fake", "", None))


def test_add_adapter_commands_registers_exactly_the_check_and_daraja_urls_handlers():
    parser = argparse.ArgumentParser()
    handlers = cli.add_adapter_commands(parser.add_subparsers(dest="group"))
    assert set(handlers) == {("adapters", "check"), ("adapters", "daraja-urls")}
    parsed = parser.parse_args(["adapters", "check", "--timeout", "2"])
    assert parsed.timeout == 2.0
    parsed = parser.parse_args(
        ["adapters", "daraja-urls", "--c2b", "600100", "--c2b", "600200", "--billing", "4001234"]
    )
    assert parsed.c2b == ["600100", "600200"] and parsed.billing == ["4001234"]
    with pytest.raises(SystemExit):
        parser.parse_args(["adapters"])


def test_a_verifier_without_a_healthcheck_is_left_out_rather_than_crashing(monkeypatch):
    class Bare:
        name = "bare"

        def verify(self, secret, code, at):
            return None

    monkeypatch.setattr(cli.totp, "select", lambda s: Bare())
    adapters = cli.selected_adapters(Settings(_env_file=None))
    assert all(hasattr(a, "healthcheck") for a in adapters)
    assert FakeBreachedPasswordChecker().name == "fake"


def test_daraja_urls_prints_each_door_with_its_secret_to_stdout_only(monkeypatch, capsys, caplog):
    key = secrets.token_urlsafe(32)
    s = Settings(daraja_webhook_key=key, daraja_callback_base_url="https://api.rada.example/", _env_file=None)
    monkeypatch.setattr(cli, "settings", lambda: s)
    assert cli.cmd_adapters_daraja_urls(argparse.Namespace(c2b=["600100"], billing=[])) == 0
    out = capsys.readouterr()
    lines = dict(line.rsplit(" ", 1) for line in out.out.splitlines())
    assert {label.strip() for label in lines} == {
        "status result",
        "status timeout",
        "pull",
        "c2b 600100 confirmation",
        "c2b 600100 validation",
    }
    assert f"https://api.rada.example/payments/status/result/{status_path_secret(key, 'result')}" in lines.values()
    assert f"https://api.rada.example/payments/c2b/600100/{c2b_path_secret(key, '600100')}" in lines.values()
    assert out.err == "" and not caplog.records


@pytest.mark.parametrize(
    "update, code",
    [
        ({"daraja_callback_base_url": "https://api.rada.example"}, "callback_not_configured"),
        ({"daraja_webhook_key": "set"}, "missing_setting"),
        ({"daraja_webhook_key": "set", "daraja_callback_base_url": "http://api.rada.example"}, "bad_callback_base_url"),
    ],
)
def test_daraja_urls_names_what_is_missing_and_prints_no_url(monkeypatch, capsys, update, code):
    if update.get("daraja_webhook_key") == "set":
        update = {**update, "daraja_webhook_key": secrets.token_urlsafe(32)}
    monkeypatch.setattr(cli, "settings", lambda: Settings(**update, _env_file=None))
    assert cli.cmd_adapters_daraja_urls(argparse.Namespace(c2b=["600100"], billing=[])) == 1
    out = capsys.readouterr()
    assert out.out == "" and code in out.err
