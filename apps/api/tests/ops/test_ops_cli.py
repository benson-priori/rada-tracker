import argparse
from datetime import date
from pathlib import Path

import pytest

from rada.ops import cli, ops_cli, sms_budget


def parser():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="group", required=True)
    handlers = ops_cli.add_ops_commands(sub)
    return p, handlers


def test_every_subcommand_has_a_handler():
    p, handlers = parser()
    for argv in (
        ["ops", "readyz"],
        ["ops", "backup"],
        ["ops", "restore-drill"],
        ["ops", "lock"],
        ["ops", "sms-budget"],
        ["canary", "check"],
        ["canary", "run"],
    ):
        args = p.parse_args(argv)
        assert (args.group, args.action) in handlers


def test_backup_and_drill_options_parse():
    p, _ = parser()
    a = p.parse_args(["ops", "backup", "--dir", "x", "--label", "nightly", "--no-upload"])
    assert a.dir == Path("x") and a.label == "nightly" and a.no_upload is True
    a = p.parse_args(["ops", "restore-drill", "--dir", "y", "--target-admin-dsn", "postgresql://a@h/p", "--keep"])
    assert a.dir == Path("y") and a.target_admin_dsn == "postgresql://a@h/p" and a.keep is True
    a = p.parse_args(
        ["canary", "run", "--imei", "001000000000017", "--host", "127.0.0.1", "--port", "5027", "--budget", "30"]
    )
    assert a.imei == "001000000000017" and a.port == 5027 and a.budget == 30.0
    a = p.parse_args(["ops", "lock", "--check"])
    assert a.check is True


def test_lock_command_is_universal_and_hashed():
    cmd = ops_cli.lock_command("out.lock")
    assert cmd[1:3] == ["pip", "compile"]
    assert "pyproject.toml" in cmd and "--universal" in cmd and "--generate-hashes" in cmd
    assert cmd[cmd.index("--python-version") + 1] == "3.13" and cmd[-1] == "out.lock"
    assert ops_cli.strip_header("# a\nx==1\n# b\ny==2\n") == "x==1\ny==2"


def test_radactl_exposes_ops_and_canary_groups(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["ops", "--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "restore-drill" in out and "lock" in out
    with pytest.raises(SystemExit):
        cli.main(["canary", "run", "--help"])


def test_canary_run_reports_failure_as_exit_code_1(capsys, monkeypatch):
    monkeypatch.delenv("RADA_HEALTHCHECKS_PING_KEY", raising=False)
    monkeypatch.setenv("RADA_CANARY_IMEI", "001000000000017")
    monkeypatch.setenv("RADA_LOG_FORMAT", "text")
    from rada.core import settings as settings_mod

    settings_mod.settings.cache_clear()
    try:
        rc = cli.main(["canary", "run", "--host", "127.0.0.1", "--port", "1", "--budget", "3"])
    finally:
        settings_mod.settings.cache_clear()
    assert rc == 1
    assert "canary FAILED" in capsys.readouterr().err


@pytest.mark.parametrize(("imei", "code"), [(None, ops_cli.CANARY_OFF), ("001000000000017", 0)])
def test_canary_check_lets_systemd_skip_the_unit_while_the_canary_is_off(imei, code, monkeypatch, capsys):
    if imei is None:
        monkeypatch.delenv("RADA_CANARY_IMEI", raising=False)
    else:
        monkeypatch.setenv("RADA_CANARY_IMEI", imei)
    from rada.core import settings as settings_mod

    settings_mod.settings.cache_clear()
    try:
        rc = cli.main(["canary", "check"])
    finally:
        settings_mod.settings.cache_clear()
    assert rc == code
    if imei is None:
        assert 1 <= rc <= 254, "ExecCondition skips the unit only on 1 to 254; 255 would fail it"
        assert "canary off" in capsys.readouterr().out


def test_canary_run_refuses_a_real_trackers_imei(capsys, monkeypatch):
    monkeypatch.delenv("RADA_HEALTHCHECKS_PING_KEY", raising=False)
    monkeypatch.setenv("RADA_CANARY_IMEI", "354002395635202")
    monkeypatch.setenv("RADA_LOG_FORMAT", "text")
    from rada.core import settings as settings_mod

    settings_mod.settings.cache_clear()
    try:
        rc = cli.main(["canary", "run", "--host", "127.0.0.1", "--port", "1", "--budget", "3"])
    finally:
        settings_mod.settings.cache_clear()
    assert rc == 1 and "must be a test IMEI" in capsys.readouterr().err


@pytest.mark.parametrize(("used", "code"), [(0, 0), (250, 2)])
def test_sms_budget_exits_2_when_paging_so_systemd_keeps_failure_for_a_broken_check(used, code, monkeypatch, capsys):
    async def fake_check():
        reserve = sms_budget.SecurityReserve(5, 2500, 25)
        return sms_budget.OtpShare(date(2026, 10, 23), 50_000, 500, used * 80, used, reserve)

    monkeypatch.setenv("RADA_LOG_FORMAT", "text")
    monkeypatch.setattr(sms_budget, "check", fake_check)
    assert ops_cli.cmd_ops_sms_budget(argparse.Namespace()) == code
    assert "sms budget" in capsys.readouterr().out


def test_sms_budget_that_cannot_read_exits_1(monkeypatch, capsys):
    async def broken():
        raise ConnectionError("database gone")

    monkeypatch.setenv("RADA_LOG_FORMAT", "text")
    monkeypatch.setattr(sms_budget, "check", broken)
    assert ops_cli.cmd_ops_sms_budget(argparse.Namespace()) == 1
    assert "unreadable" in capsys.readouterr().err


@pytest.mark.parametrize("action", ["lint", "migrate"])
def test_a_db_command_refuses_a_tree_without_migrations(action, tmp_path, monkeypatch, capsys):
    """A release's venv has no db/ of its own: without RADA_DB_DIR, lint and migrate would pass having read nothing."""
    (tmp_path / "migrations").mkdir()
    monkeypatch.setenv("RADA_DB_DIR", str(tmp_path))
    from rada.core import settings as settings_mod

    settings_mod.settings.cache_clear()
    try:
        rc = cli.main(["db", action])
    finally:
        settings_mod.settings.cache_clear()
    assert rc == 1
    assert "migrations holds no .sql file" in capsys.readouterr().err
