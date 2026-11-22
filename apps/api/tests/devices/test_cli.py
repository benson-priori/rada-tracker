"""`radactl devices` runs every call as the staff user its required --actor names. There is no default actor, and the
procedures stay the authority: an unknown, disabled or non-staff actor, or a role without the command's permission,
is refused there, and the CLI names the actor, the command and the reason."""

import argparse
import asyncio
from uuid import UUID, uuid4

import asyncpg
import pytest

from rada.core.db import Db
from rada.devices import cli as devices_cli
from rada.devices.admin import Device
from rada.ops import cli
from tests.conftest import _dsn_for
from tests.contract import assert_matches_type
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits

IMEI = "352093081452277"
OTHER = "352093081452285"
SIMS = ("89254021234567890123", "89254021234567890124")
ACTIONS = {
    "list": [],
    "show": [IMEI],
    "add": [IMEI, "--model", "FMB140"],
    "rejected": [],
    "commissioned": [IMEI],
    "clear-quarantine": [IMEI, "--accept-iccid", "--expected-iccid", "89254021234567890123"],
    "correct": [IMEI, "--expected-plate", "KDM 295M", "--plate", "KDM 259M", "--reason", "misread"],
    "swap": [IMEI, OTHER, "--expected-sims", *SIMS, "--reason", "crossed at fitting"],
    "send": [IMEI, "getinfo", "--wait", "0"],
    "commands": [],
    "cancel": ["1"],
    "positions": [IMEI],
}


@pytest.mark.parametrize("action", ACTIONS)
def test_every_command_requires_an_actor(action, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["devices", action, *ACTIONS[action]])
    assert e.value.code == 2
    assert "--actor" in capsys.readouterr().err


@pytest.mark.parametrize("action", ACTIONS)
def test_every_command_takes_the_actor_as_a_uuid(action):
    p = argparse.ArgumentParser()
    handlers = {}
    devices_cli.add_device_commands(p.add_subparsers(dest="group", required=True), handlers)
    actor = uuid4()
    args = p.parse_args(["devices", action, *ACTIONS[action], "--actor", str(actor)])
    assert args.actor == actor and ("devices", action) in handlers


def test_an_actor_that_is_not_a_uuid_is_refused_before_any_call(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["devices", "list", "--actor", "bootstrap"])
    assert e.value.code == 2
    assert "invalid UUID value" in capsys.readouterr().err


@pytest.mark.parametrize("sim", ["8925", "8925402123456789012345678", "89254021234567890x23", "8925402123456789012 "])
def test_an_expected_sim_that_is_not_an_iccid_is_refused_before_any_call(sim, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(
            ["devices", "clear-quarantine", IMEI, "--accept-iccid", "--expected-iccid", sim, "--actor", str(uuid4())]
        )
    assert e.value.code == 2
    assert "an ICCID is 18 to 22 digits" in capsys.readouterr().err


async def _users(dsn: str) -> dict[str, UUID]:
    db = await Db.connect(dsn, min_size=1, max_size=1)
    try:
        users = {
            "unknown": uuid4(),
            "owner": await db.call_value(
                "identity.user_create", BOOTSTRAP, "owner_user", f"+2547{digits(8)}", None, "CLI Owner", None
            ),
        }
        for name, role in (("support", "support"), ("finance", "finance"), ("ops", "ops"), ("disabled", "ops")):
            users[name] = await db.call_value(
                "identity.user_create", BOOTSTRAP, "staff", None, f"cli-{name}-{digits(8)}@rada.example", "CLI", role
            )
        await db.call_value("identity.user_set_status", BOOTSTRAP, users["disabled"], "disabled")
        return users
    finally:
        await db.close()


@pytest.fixture(scope="module")
def users(db_ready) -> dict[str, UUID]:
    return asyncio.run(_users(_dsn_for("rada_api", db_ready)))


@pytest.fixture
def radactl(db_ready, monkeypatch):
    api = db_ready.model_copy(update={"db_api_dsn": _dsn_for("rada_api", db_ready)})
    monkeypatch.setattr(devices_cli, "settings", lambda: api)
    return lambda *argv: cli.main(["devices", *argv])


@pytest.mark.parametrize(
    ("who", "action", "reason"),
    [
        ("unknown", "list", "actor_unknown"),
        ("owner", "list", "not_staff"),
        ("disabled", "list", "actor_disabled"),
        ("finance", "list", "permission_denied"),
        ("support", "add", "permission_denied"),
        ("support", "clear-quarantine", "permission_denied"),
        ("support", "correct", "permission_denied"),
        ("support", "swap", "permission_denied"),
        ("owner", "swap", "not_staff"),
    ],
)
def test_the_procedure_refuses_an_actor_and_the_cli_says_why(radactl, users, who, action, reason, capsys):
    imei = luhn_imei("3520930" + digits(7))
    extra = {
        "add": [imei, "--model", "FMB140"],
        "clear-quarantine": [imei],
        "correct": [imei, "--expected-sim", "none", "--sim", SIMS[0], "--reason", "fitted"],
        "swap": [imei, OTHER, "--expected-sims", *SIMS, "--reason", "crossed at fitting"],
    }.get(action, [])
    assert radactl(action, *extra, "--actor", str(users[who])) == 1
    assert capsys.readouterr().err.strip() == f"error: actor {users[who]} may not run `devices {action}`: {reason}"


async def _audited_actor(dsn: str, imei: str) -> UUID | None:
    con = await asyncpg.connect(dsn)
    try:
        return await con.fetchval(
            "select actor from audit.log where what = 'devices.stock_added' and meta->>'imei' = $1", imei
        )
    finally:
        await con.close()


def test_staff_with_the_permission_run_the_command_as_themselves(db_ready, radactl, users, capsys):
    imei = luhn_imei("3520930" + digits(7))
    assert radactl("add", imei, "--model", "FMB150", "--actor", str(users["ops"])) == 0
    assert capsys.readouterr().out.strip() == f"{imei} in stock as FMB150"
    assert asyncio.run(_audited_actor(_dsn_for("postgres", db_ready), imei)) == users["ops"]
    assert radactl("list", "--imei", imei, "--actor", str(users["support"])) == 0
    assert imei in capsys.readouterr().out


async def _device(dsn: str, imei: str, sql: str = "", *args):
    con = await asyncpg.connect(dsn)
    try:
        if sql:
            await con.execute(sql, imei, *args)
        return await con.fetchrow(
            "select quarantined, sim_iccid, attested_iccid from devices.devices where imei = $1", imei
        )
    finally:
        await con.close()


def shown(out: str) -> dict[str, str]:
    return {line[:14].strip(): line[15:] for line in out.splitlines()}


def test_ops_see_a_quarantine_clear_it_and_may_accept_the_sim_the_tracker_reports(db_ready, radactl, users, capsys):
    owner = _dsn_for("postgres", db_ready)
    imei, inventory, attested = luhn_imei("3520930" + digits(7)), "89254" + digits(14), "89254" + digits(14)
    assert radactl("add", imei, "--model", "FMB140", "--sim", inventory, "--actor", str(users["ops"])) == 0
    asyncio.run(
        _device(
            owner, imei, "update devices.devices set quarantined = true, attested_iccid = $2 where imei = $1", attested
        )
    )
    capsys.readouterr()

    assert radactl("list", "--imei", imei, "--actor", str(users["support"])) == 0
    assert capsys.readouterr().out.splitlines()[1].endswith("  QUARANTINED")
    assert radactl("show", imei, "--actor", str(users["support"])) == 0
    before = shown(capsys.readouterr().out)
    assert (before["quarantined"], before["inventory SIM"], before["reported SIM"], before["SIM matches"]) == (
        "YES",
        inventory,
        attested,
        "NO",
    )

    assert radactl("clear-quarantine", imei, "--accept-iccid", "--actor", str(users["ops"])) == 2
    assert "--accept-iccid needs --expected-iccid" in capsys.readouterr().err
    assert asyncio.run(_device(owner, imei))["quarantined"] is True
    stale = ("--accept-iccid", "--expected-iccid", inventory, "--actor", str(users["ops"]))
    assert radactl("clear-quarantine", imei, *stale) == 1
    assert "another SIM" in capsys.readouterr().err
    assert asyncio.run(_device(owner, imei))["quarantined"] is True
    seen = ("--accept-iccid", "--expected-iccid", attested, "--actor", str(users["ops"]))
    assert radactl("clear-quarantine", imei, *seen) == 0
    assert capsys.readouterr().out.strip() == f"{imei} out of quarantine; the SIM it reports is now the inventory SIM"
    after = asyncio.run(_device(owner, imei))
    assert after["quarantined"] is False and after["sim_iccid"] == attested
    assert radactl("show", imei, "--actor", str(users["support"])) == 0
    now = shown(capsys.readouterr().out)
    assert (now["quarantined"], now["inventory SIM"], now["SIM matches"]) == ("no", attested, "yes")
    assert radactl("list", "--imei", imei, "--actor", str(users["support"])) == 0
    assert "QUARANTINED" not in capsys.readouterr().out


def test_show_says_when_a_tracker_is_not_in_inventory(radactl, users, capsys):
    imei = luhn_imei("3520930" + digits(7))
    assert radactl("show", imei, "--actor", str(users["support"])) == 1
    assert capsys.readouterr().err.strip() == f"{imei} is not in inventory"


def test_a_device_is_the_published_device_t():
    assert_matches_type(Device, "devices.device_t")


async def _records(dsn: str, *imeis: str) -> dict:
    con = await asyncpg.connect(dsn)
    try:
        rows = await con.fetch("select imei, sim_iccid, plate from devices.devices where imei = any($1)", list(imeis))
        audits = await con.fetch(
            "select meta->>'imei' as imei, actor, meta->>'reason' as reason from audit.log "
            "where what = 'devices.records_corrected' and meta->>'imei' = any($1) order by id",
            list(imeis),
        )
        return {"rows": {r["imei"]: (r["sim_iccid"], r["plate"]) for r in rows}, "audits": [tuple(a) for a in audits]}
    finally:
        await con.close()


def test_ops_swap_sims_crossed_at_fitting_and_a_stale_or_reversed_read_changes_nothing(
    db_ready, radactl, users, capsys
):
    owner = _dsn_for("postgres", db_ready)
    a, b = luhn_imei("3520930" + digits(7)), luhn_imei("3520930" + digits(7))
    sa, sb = "89254" + digits(14), "89254" + digits(14)
    for imei, sim, plate in ((a, sa, "KDM 295M"), (b, sb, "KDA 123X")):
        assert (
            radactl("add", imei, "--model", "FMB150", "--sim", sim, "--plate", plate, "--actor", str(users["ops"])) == 0
        )
    asyncio.run(
        _device(owner, a, "update devices.devices set quarantined = true, attested_iccid = $2 where imei = $1", sb)
    )
    capsys.readouterr()
    as_ops = ("--reason", "SIMs crossed at fitting", "--actor", str(users["ops"]))

    assert radactl("swap", a, b, "--expected-sims", "89254" + digits(14), sb, *as_ops) == 1
    assert capsys.readouterr().err.strip() == f"error: the SIM of {a} changed since it was read"
    assert radactl("swap", a, b, "--expected-sims", sb, sa, *as_ops) == 0
    out = capsys.readouterr()
    assert out.out.splitlines()[0] == f"{a}: unchanged, SIM {sa} (it reports {sb}), plate KDM 295M"
    assert "nothing changed" in out.err
    assert asyncio.run(_records(owner, a, b)) == {"rows": {a: (sa, "KDM 295M"), b: (sb, "KDA 123X")}, "audits": []}

    assert radactl("swap", a, b, "--expected-sims", sa, sb, *as_ops) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"{a}: SIM {sb} (the SIM it reports), plate KDM 295M",
        f"  still quarantined: run `devices clear-quarantine {a}` once it is trusted",
        f"{b}: SIM {sa} (no SIM reported yet), plate KDA 123X",
    ]
    done = asyncio.run(_records(owner, a, b))
    assert done["rows"] == {a: (sb, "KDM 295M"), b: (sa, "KDA 123X")}
    assert done["audits"] == [
        (a, users["ops"], "SIMs crossed at fitting"),
        (b, users["ops"], "SIMs crossed at fitting"),
    ]

    assert radactl("swap", a, b, "--expected-plates", "kdm 295m", "KDA 123X", *as_ops) == 0
    assert asyncio.run(_records(owner, a, b))["rows"] == {a: (sb, "KDA 123X"), b: (sa, "KDM 295M")}


def test_ops_correct_one_tracker_and_each_value_needs_the_one_read(db_ready, radactl, users, capsys):
    owner = _dsn_for("postgres", db_ready)
    imei, sim = luhn_imei("3520930" + digits(7)), "89254" + digits(14)
    assert radactl("add", imei, "--model", "FMB140", "--plate", "KBZ 100A", "--actor", str(users["ops"])) == 0
    capsys.readouterr()
    as_ops = ("--reason", "fitted without a SIM on record", "--actor", str(users["ops"]))

    assert radactl("correct", imei, "--sim", sim, *as_ops) == 2
    assert "--sim needs --expected-sim" in capsys.readouterr().err
    assert radactl("correct", imei, *as_ops) == 2
    assert "give --sim or --plate" in capsys.readouterr().err
    assert (
        radactl(
            "correct",
            imei,
            "--expected-sim",
            "none",
            "--sim",
            sim,
            "--expected-plate",
            "KBZ 100A",
            "--plate",
            "none",
            *as_ops,
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == f"{imei}: SIM {sim} (no SIM reported yet), plate -"
    assert asyncio.run(_records(owner, imei))["rows"] == {imei: (sim, None)}


def test_swap_needs_the_values_each_tracker_holds(radactl, users, capsys):
    assert radactl("swap", IMEI, OTHER, "--reason", "crossed", "--actor", str(users["ops"])) == 2
    assert "give --expected-sims, --expected-plates or both" in capsys.readouterr().err


def test_a_value_that_is_not_an_iccid_is_refused_before_any_call(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(
            [
                "devices",
                "swap",
                IMEI,
                OTHER,
                "--expected-sims",
                "8925",
                SIMS[1],
                "--reason",
                "x",
                "--actor",
                str(uuid4()),
            ]
        )
    assert e.value.code == 2
    assert "an ICCID is 18 to 22 digits" in capsys.readouterr().err
