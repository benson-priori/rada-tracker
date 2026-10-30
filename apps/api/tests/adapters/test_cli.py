import argparse

import pytest

from rada.adapters import cli
from rada.adapters.breach.fake import FakeBreachedPasswordChecker
from rada.adapters.errors import HealthResult
from rada.core.settings import Settings
from tests.adapters.stub_db import StubDb


def args(timeout: float = 10.0) -> argparse.Namespace:
    return argparse.Namespace(timeout=timeout, database=False)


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
}


def test_selected_adapters_covers_every_port():
    names = {getattr(a, "name", type(a).__name__) for a in cli.selected_adapters(Settings(_env_file=None))}
    assert names == {"fake", "none", "rfc6238"}
    assert len(cli.selected_adapters(Settings(_env_file=None))) == 6


async def test_run_checks_reports_one_result_per_adapter():
    results = await cli.run_checks(Settings(_env_file=None), connect=None)
    assert len(results) == 6 and all(r.ok for r in results)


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

    results = await cli.run_checks(Settings(_env_file=None), connect=refuse)
    assert len(results) == 7 and sum(not r.ok for r in results) == 1
    assert results[-1].adapter == "database" and results[-1].detail.endswith("ConnectionRefusedError")


def test_check_skips_the_database_when_asked():
    parser = argparse.ArgumentParser()
    cli.add_adapter_commands(parser.add_subparsers(dest="group"))
    assert parser.parse_args(["adapters", "check"]).database is True
    assert parser.parse_args(["adapters", "check", "--no-database"]).database is False


def test_check_exits_zero_when_every_adapter_is_healthy(monkeypatch, capsys):
    assert cli.cmd_adapters_check(args()) == 0
    out = capsys.readouterr().out
    assert out.count("ok  ") == 6 and "FAIL" not in out


def test_check_exits_one_and_names_the_adapter_when_one_is_unhealthy(monkeypatch, capsys):
    async def one_sick(settings, timeout=10.0, *, connect=None):
        return [HealthResult(True, "fake", "", 1), HealthResult(False, "hibp", "connect_failed", 2)]

    monkeypatch.setattr(cli, "run_checks", one_sick)
    assert cli.cmd_adapters_check(args()) == 1
    out = capsys.readouterr().out
    assert "FAIL hibp" in out and "connect_failed" in out


def test_a_misconfiguration_is_reported_not_raised_as_a_traceback(monkeypatch, capsys):
    """This command is what an operator runs to diagnose configuration, so it must survive a bad one."""
    monkeypatch.setattr(cli, "settings", lambda: Settings(environment="production", geocoder="none", _env_file=None))
    assert cli.cmd_adapters_check(args()) == 1
    captured = capsys.readouterr()
    assert "FAIL selection" in captured.err
    assert "fake_breach_checker_in_production" in captured.err and "hibp" in captured.err


def test_format_result_shows_state_name_latency_and_detail():
    assert cli.format_result(HealthResult(True, "fake", "", 0)).startswith("ok  ")
    line = cli.format_result(HealthResult(False, "nominatim", "data updated 2026-10-15", 12))
    assert line.startswith("FAIL") and "nominatim" in line and "12 ms" in line and "data updated" in line
    assert "-" in cli.format_result(HealthResult(True, "fake", "", None))


def test_add_adapter_commands_registers_exactly_the_check_handler():
    parser = argparse.ArgumentParser()
    handlers = cli.add_adapter_commands(parser.add_subparsers(dest="group"))
    assert set(handlers) == {("adapters", "check")}
    parsed = parser.parse_args(["adapters", "check", "--timeout", "2"])
    assert parsed.timeout == 2.0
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
