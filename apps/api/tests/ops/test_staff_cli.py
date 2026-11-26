"""`radactl staff` is how the droplet gets its first office user: the bootstrap actor creates a staff user, sets its
password and enrols its authenticator, and that user can then sign in with both; a real super then disables the
bootstrap actor, and the last active super cannot be disabled. A password is never an argument, it
goes through the policy and the breached-password check (which fails closed, and says so), and neither it nor the TOTP
secret reaches a log. Every refusal is a sentence the operator can act on."""

import argparse
import asyncio
import base64
import io
import logging
import secrets
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import asyncpg
import pytest
from pydantic import SecretStr

from rada.adapters.breach import FakeBreachedPasswordChecker
from rada.adapters.totp.port import secret_from_base32
from rada.core.db import Db
from rada.core.errors import Invalid
from rada.identity.errors import Unavailable
from rada.identity.users import IdentityUsers, User
from rada.ops import cli, staff_cli
from tests.conftest import _dsn_for
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits

PASSWORD = "a long office passphrase 2026"
TOTP_KEY = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


class Tty(io.StringIO):
    def isatty(self) -> bool:
        return True


def commands() -> dict[str, argparse.ArgumentParser]:
    p = argparse.ArgumentParser()
    staff_cli.add_staff_commands(p.add_subparsers(dest="group"), {})
    [group] = [a for a in p._actions if isinstance(a, argparse._SubParsersAction)]
    [actions] = [a for a in group.choices["staff"]._actions if isinstance(a, argparse._SubParsersAction)]
    return actions.choices


def test_no_command_takes_a_password_or_a_secret_as_an_argument():
    dests = {name: {a.dest for a in c._actions} for name, c in commands().items()}
    assert dests["password"] == {"help", "actor", "user_id"}
    assert dests["totp"] == {"help", "actor", "user_id", "replace", "to_pipe"}
    assert dests["create"] == {"help", "actor", "email", "name", "role"}
    assert dests["disable"] == {"help", "actor", "user_id"}
    assert dests["phone"] == {"help", "actor", "user_id"}


def test_a_password_typed_on_the_command_line_is_refused_before_anything_runs(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["staff", "password", str(uuid4()), PASSWORD, "--actor", "bootstrap"])
    assert e.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_the_actor_is_required_and_is_a_staff_id_or_bootstrap(capsys):
    assert staff_cli.actor_id("bootstrap") == BOOTSTRAP
    for argv in (["staff", "totp", str(uuid4())], ["staff", "totp", str(uuid4()), "--actor", "root"]):
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 2
    assert "--actor" in capsys.readouterr().err


def test_at_a_terminal_the_password_is_asked_twice_without_echo():
    asked = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        return PASSWORD

    assert staff_cli.read_password(Tty(), ask) == PASSWORD
    assert len(asked) == 2
    answers = iter([PASSWORD, PASSWORD + "x"])
    with pytest.raises(Invalid) as e:
        staff_cli.read_password(Tty(), lambda _: next(answers))
    assert e.value.code == "password_mismatch"


def test_piped_the_password_is_the_first_line_with_only_its_line_ending_dropped():
    assert staff_cli.read_password(io.StringIO(f" {PASSWORD} \r\nignored\n")) == f" {PASSWORD} "
    with pytest.raises(Invalid) as e:
        staff_cli.read_password(io.StringIO(""))
    assert e.value.code == "password_missing"


def test_a_phone_typed_on_the_command_line_is_refused_before_anything_runs(capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(["staff", "phone", str(uuid4()), f"+2547{digits(8)}", "--actor", "bootstrap"])
    assert e.value.code == 2
    assert "unrecognized arguments" in capsys.readouterr().err


def test_the_phone_is_asked_twice_and_normalised_to_plus_254():
    local = f"07{digits(2)} {digits(3)} {digits(3)}"
    assert staff_cli.read_phone(Tty(), lambda _: local) == "+254" + local[1:].replace(" ", "")
    for answers, reason in (
        ([local, local + "1"], "phone_mismatch"),
        (["12345", "12345"], "phone_invalid"),
        (["", ""], "phone_missing"),
    ):
        typed = iter(answers)
        with pytest.raises(Invalid) as e:
            staff_cli.read_phone(Tty(), lambda _, typed=typed: next(typed))
        assert e.value.code == reason
    assert staff_cli.read_phone(io.StringIO(f"{local}\nignored\n")).startswith("+2547")


def test_an_unreachable_breach_check_says_the_password_was_not_set():
    said = staff_cli.refusal(Unavailable(code="breach_check_unavailable"))
    assert "NOT set" in said and "fails closed" in said and said.endswith("(breach_check_unavailable)")


async def _call(dsn: str, proc: str, *args):
    db = await Db.connect(dsn, min_size=1, max_size=1)
    try:
        return await db.call_value(proc, *args)
    finally:
        await db.close()


async def _user(dsn: str, user: UUID) -> User:
    db = await Db.connect(dsn, min_size=1, max_size=1)
    try:
        return await IdentityUsers(db).user_get(BOOTSTRAP, user)
    finally:
        await db.close()


@pytest.fixture
def api(db_ready):
    return db_ready.model_copy(
        update={
            "db_api_dsn": _dsn_for("rada_api", db_ready),
            "totp_key": SecretStr(TOTP_KEY),
            "totp_verifier": "rfc6238",
        }
    )


@pytest.fixture
def radactl(api, monkeypatch, capsys):
    monkeypatch.setattr(staff_cli, "settings", lambda: api)

    def run(*argv: str, stdin: str = "") -> tuple[int, str, str]:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        code = cli.main(["staff", *argv])
        out, err = capsys.readouterr()
        return code, out, err

    return run


@pytest.fixture
def breach_checker(monkeypatch) -> FakeBreachedPasswordChecker:
    checker = FakeBreachedPasswordChecker()
    monkeypatch.setattr(staff_cli.breach, "select", lambda s: checker)
    return checker


def created(radactl, role: str = "ops", actor: str = "bootstrap") -> tuple[UUID, str]:
    email = f"office-{digits(8)}@rada.example"
    code, out, err = radactl("create", "--email", email, "--name", "Office User", "--role", role, "--actor", actor)
    assert code == 0, err
    return UUID(out.split()[3]), email


async def _signed_in(api, email: str, _secret: bytes = b""):
    import re

    from rada.adapters.email import FakeEmailGateway

    db = await Db.connect(api.db_api_dsn, min_size=1, max_size=1)
    try:
        staff = staff_cli.staff_domain(api, db)
        fake_email = FakeEmailGateway()
        staff.email = fake_email
        pending = await staff.login(email, PASSWORD, ip="127.0.0.1", user_agent="pytest")
        m = re.search(r"\b(\d{6})\b", fake_email.sent[-1].body_text)
        assert m is not None
        return await staff.totp_login(pending.login_token, m.group(1), ip="127.0.0.1", user_agent="pytest")
    finally:
        await db.close()


def test_the_bootstrap_actor_sets_up_a_staff_user_who_then_signs_in_with_password_and_totp(
    api, radactl, breach_checker, caplog
):
    caplog.set_level(logging.DEBUG)
    user, email = created(radactl)
    before = asyncio.run(_user(api.db_api_dsn, user))
    assert (before.kind, before.role, before.has_password, before.has_totp) == ("staff", "ops", False, False)

    code, out, err = radactl("password", str(user), "--actor", "bootstrap", stdin=PASSWORD + "\n")
    assert (code, err) == (0, "")
    assert out.strip() == f"password set for {email}; every session they had is signed out"
    assert breach_checker.checks == 1

    code, out, err = radactl("totp", str(user), "--actor", "bootstrap", "--to-pipe")
    assert (code, err) == (0, "")
    [uri] = [line for line in out.splitlines() if "otpauth://" in line]
    assert uri.startswith("otpauth://totp/")
    secret = parse_qs(urlparse(uri).query)["secret"][0]

    after = asyncio.run(_user(api.db_api_dsn, user))
    assert (after.has_password, after.has_totp) == (True, True)
    assert asyncio.run(_signed_in(api, email, secret_from_base32(secret))).access_token
    assert PASSWORD not in caplog.text and secret not in caplog.text and "otpauth" not in caplog.text


def test_an_authenticator_is_replaced_only_when_asked(radactl, breach_checker):
    user, _ = created(radactl)
    first = radactl("totp", str(user), "--actor", "bootstrap", "--to-pipe")[1]
    code, out, err = radactl("totp", str(user), "--actor", "bootstrap", "--to-pipe")
    assert (code, out) == (1, "")
    assert err.strip() == f"error: {staff_cli.REFUSALS['totp_present']} (totp_present)"
    code, again, _ = radactl("totp", str(user), "--actor", "bootstrap", "--replace", "--to-pipe")
    assert code == 0 and again != first


def test_the_authenticator_link_goes_into_a_pipe_or_file_only_when_asked(api, radactl, breach_checker):
    user, _ = created(radactl)
    code, out, err = radactl("totp", str(user), "--actor", "bootstrap")
    assert (code, out) == (1, "")
    assert err.strip() == f"error: {staff_cli.REFUSALS['totp_not_terminal']} (totp_not_terminal)"
    assert asyncio.run(_user(api.db_api_dsn, user)).has_totp is False


def test_an_unreachable_breach_check_refuses_the_password_and_sets_nothing(api, radactl, breach_checker, caplog):
    caplog.set_level(logging.DEBUG)
    user, _ = created(radactl)
    breach_checker.fail_next("temporary")
    code, out, err = radactl("password", str(user), "--actor", "bootstrap", stdin=PASSWORD + "\n")
    assert (code, out) == (1, "")
    assert "the password was NOT set" in err and "fails closed" in err
    assert asyncio.run(_user(api.db_api_dsn, user)).has_password is False
    assert PASSWORD not in caplog.text


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("too short", "password_too_short"),
        ("office-{local} is my password", "password_contains_email"),
        ("correct horse battery staple", "password_breached"),
    ],
)
def test_the_password_policy_and_the_breach_check_refuse_in_plain_words(api, radactl, breach_checker, password, reason):
    breach_checker.add("correct horse battery staple")
    user, email = created(radactl)
    password = password.replace("office-{local}", email.split("@")[0])
    code, _, err = radactl("password", str(user), "--actor", "bootstrap", stdin=password + "\n")
    assert code == 1
    assert err.strip() == f"error: {staff_cli.REFUSALS[reason]} ({reason})"
    assert asyncio.run(_user(api.db_api_dsn, user)).has_password is False


def test_a_staff_user_sets_their_own_password_but_not_anyone_elses(api, radactl, breach_checker):
    me, _ = created(radactl)
    other, _ = created(radactl)
    assert radactl("password", str(me), "--actor", str(me), stdin=PASSWORD + "\n")[0] == 0
    code, _, err = radactl("password", str(other), "--actor", str(me), stdin=PASSWORD + "\n")
    assert code == 1
    assert err.strip().endswith("(permission_denied)") and "staff_manage" in err
    assert asyncio.run(_user(api.db_api_dsn, other)).has_password is False


def test_an_actor_or_a_user_that_cannot_be_used_is_named_plainly(api, radactl, breach_checker):
    dsn = api.db_api_dsn
    owner = asyncio.run(
        _call(dsn, "identity.user_create", BOOTSTRAP, "owner_user", f"+2547{digits(8)}", None, "Owner", None)
    )
    disabled, _ = created(radactl)
    asyncio.run(_call(dsn, "identity.user_set_status", BOOTSTRAP, disabled, "disabled"))
    for actor, target, reason in (
        (uuid4(), BOOTSTRAP, "actor_unknown"),
        (owner, BOOTSTRAP, "not_staff"),
        (disabled, disabled, "actor_disabled"),
        (BOOTSTRAP, owner, "user_unknown"),
        (BOOTSTRAP, uuid4(), "user_unknown"),
    ):
        code, out, err = radactl("totp", str(target), "--actor", str(actor), "--to-pipe")
        assert (code, out, err.strip()) == (1, "", f"error: {staff_cli.REFUSALS[reason]} ({reason})"), actor


async def _supers(dsn: str, sql: str, *args):
    con = await asyncpg.connect(dsn)
    try:
        return await con.fetch(sql, *args)
    finally:
        await con.close()


@pytest.fixture
def sole_super(db_ready):
    """A trusted super who, with the bootstrap actor, is the only active super. Other tests' supers are set aside and
    every super's status and trust are put back after, since the run's other tests act as the bootstrap actor."""
    owner = _dsn_for("postgres", db_ready)
    saved = asyncio.run(
        _supers(
            owner, "select id, status, trusted_from from identity.users where kind = 'staff' and staff_role = 'super'"
        )
    )
    put = "update identity.users set status = $2, trusted_from = $3 where id = $1"
    asyncio.run(
        _supers(
            owner, "update identity.users set status = 'disabled' where staff_role = 'super' and id <> $1", BOOTSTRAP
        )
    )
    [row] = asyncio.run(
        _supers(
            owner,
            "insert into identity.users (kind, email, name, staff_role, trusted_from)"
            " values ('staff', $1, 'Office Super', 'super', now() - interval '73 hours') returning id",
            f"super-{digits(8)}@rada.example",
        )
    )
    try:
        yield row["id"]
    finally:
        for r in saved:
            asyncio.run(_supers(owner, put, r["id"], r["status"], r["trusted_from"]))
        asyncio.run(_supers(owner, "update identity.users set status = 'disabled' where id = $1", row["id"]))


def test_a_real_super_disables_the_bootstrap_actor_and_carries_on_without_it(radactl, sole_super):
    code, out, err = radactl("disable", "bootstrap", "--actor", str(sole_super))
    assert (code, err) == (0, "")
    assert out.strip() == "disabled bootstrap@rada.invalid; every session they had is signed out"

    created(radactl, actor=str(sole_super))
    email = f"office-{digits(8)}@rada.example"
    code, out, err = radactl("create", "--email", email, "--name", "Too Late", "--role", "ops", "--actor", "bootstrap")
    assert (code, out, err.strip()) == (1, "", f"error: {staff_cli.REFUSALS['actor_disabled']} (actor_disabled)")

    code, out, err = radactl("disable", str(sole_super), "--actor", str(sole_super))
    assert (code, out, err.strip()) == (1, "", f"error: {staff_cli.REFUSALS['last_super']} (last_super)")


def test_a_super_sets_a_staff_phone_and_only_its_last_three_digits_are_shown(api, radactl):
    user, email = created(radactl)
    phone = f"+2547{digits(8)}"
    code, out, err = radactl("phone", str(user), "--actor", "bootstrap", stdin=phone + "\n")
    assert (code, err) == (0, "")
    assert out.strip() == f"phone ending {phone[-3:]} set for {email}; security alerts now reach it"
    assert asyncio.run(_user(api.db_api_dsn, user)).phone == phone

    other = f"+2541{digits(8)}"
    code, out, err = radactl("phone", str(user), "--actor", "bootstrap", stdin=other + "\n")
    assert code == 0, err
    replaced = f"this replaces the phone ending {phone[-3:]}, which then stops receiving security alerts"
    assert out.splitlines()[0] == replaced
    assert phone not in out + err and other not in out + err
    assert asyncio.run(_user(api.db_api_dsn, user)).phone == other


def test_a_staff_phone_is_refused_when_taken_or_when_the_actor_may_not_manage_staff(api, radactl):
    first, _ = created(radactl)
    second, _ = created(radactl)
    phone = f"+2547{digits(8)}"
    assert radactl("phone", str(first), "--actor", "bootstrap", stdin=phone + "\n")[0] == 0
    for actor, typed, reason in (
        ("bootstrap", phone, "phone_in_use"),
        (str(first), f"+2541{digits(8)}", "permission_denied"),
    ):
        code, out, err = radactl("phone", str(second), "--actor", actor, stdin=typed + "\n")
        assert (code, out, err.strip()) == (1, "", f"error: {staff_cli.REFUSALS[reason]} ({reason})"), reason
    assert asyncio.run(_user(api.db_api_dsn, second)).phone is None
