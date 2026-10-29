import base64
import os
import re
import secrets

import asyncpg
import pytest

from rada.ops import migrate as m

ADMIN_DSN = "postgresql://admin@db.invalid:5432/postgres"
VERIFIER = re.compile(r"^SCRAM-SHA-256\$4096:[A-Za-z0-9+/]{22}==\$[A-Za-z0-9+/]{43}=:[A-Za-z0-9+/]{43}=$")


def dsn(role: str, password: str) -> str:
    return f"postgresql://{role}:{password}@db.invalid:5432/rada"


class FakeAdmin:
    """The admin connection init talks to: it records every statement and answers the catalogue questions."""

    def __init__(self, *, holds_owner=True, grant_gives_owner=True, lacking=()):
        self.sent: list[str] = []
        self.holds_owner = holds_owner
        self.grant_gives_owner = grant_gives_owner
        self.lacking = list(lacking)

    async def fetchval(self, sql, *args):
        self.sent.append(" ".join([sql, *map(str, args)]))
        if "array_agg" in sql:
            return self.lacking
        if "pg_has_role" in sql:
            return self.holds_owner
        if sql.startswith("select format("):
            return f"alter role {args[0]} with password '{args[1]}'"
        return True

    async def execute(self, sql, *args):
        self.sent.append(" ".join([sql, *map(str, args)]))
        if sql.startswith("grant rada_owner"):
            self.holds_owner = self.grant_gives_owner

    async def close(self):
        pass


class Accepted:
    async def close(self):
        pass


def fake_cluster(monkeypatch, admin: FakeAdmin, accepted: set[str]):
    async def connect(target, timeout=None):
        if target == ADMIN_DSN:
            return admin
        if target in accepted:
            return Accepted()
        raise asyncpg.InvalidPasswordError("password authentication failed")

    monkeypatch.setattr(m.asyncpg, "connect", connect)


def test_the_verifier_has_postgres_shape_and_a_fresh_salt_each_time():
    password = secrets.token_urlsafe(18)
    first, second = m.scram_verifier(password), m.scram_verifier(password)
    assert VERIFIER.match(first), first
    assert first != second
    assert password not in first


def test_the_verifier_is_determined_by_the_salt():
    salt = bytes(range(16))
    assert m.scram_verifier("pencil", salt=salt) == m.scram_verifier("pencil", salt=salt)
    assert m.scram_verifier("pencil", salt=salt) != m.scram_verifier("pencils", salt=salt)


@pytest.mark.parametrize("password", ["", "p" + chr(0xE4) + "ss", "tab" + chr(9) + "bed", "line" + chr(10) + "x"])
def test_the_verifier_refuses_anything_but_printable_ascii(password):
    with pytest.raises(ValueError, match="printable ASCII"):
        m.scram_verifier(password)


async def test_init_sends_a_verifier_never_the_password_and_nothing_for_a_dsn_that_logs_in(monkeypatch):
    stale, current = secrets.token_urlsafe(18), secrets.token_urlsafe(18)
    admin = FakeAdmin()
    fake_cluster(monkeypatch, admin, {dsn("rada_api", current)})
    logged: list[str] = []
    await m.init_database(
        ADMIN_DSN,
        "rada",
        log=logged.append,
        dsns={"rada_listener": dsn("rada_listener", stale), "rada_api": dsn("rada_api", current)},
    )
    for line in admin.sent + logged:
        assert stale not in line and current not in line
    passwords = [s for s in admin.sent if s.startswith("alter role") and "password" in s]
    assert len(passwords) == 1
    assert passwords[0].startswith("alter role rada_listener with password 'SCRAM-SHA-256$4096:")
    assert VERIFIER.match(passwords[0].split("'")[1])


async def test_init_leaves_the_owner_grant_alone_when_set_and_usage_are_held(monkeypatch):
    admin = FakeAdmin(holds_owner=True)
    fake_cluster(monkeypatch, admin, set())
    await m.init_database(ADMIN_DSN, "rada", log=lambda *_: None, dsns={})
    assert not [s for s in admin.sent if s.startswith("grant")]


async def test_init_grants_the_owner_with_inherit_and_set_when_either_is_missing(monkeypatch):
    admin = FakeAdmin(holds_owner=False)
    fake_cluster(monkeypatch, admin, set())
    await m.init_database(ADMIN_DSN, "rada", log=lambda *_: None, dsns={})
    assert [s for s in admin.sent if s.startswith("grant")] == [
        "grant rada_owner to current_user with inherit true, set true"
    ]


async def test_init_refuses_when_the_grant_leaves_set_or_usage_missing(monkeypatch):
    admin = FakeAdmin(holds_owner=False, grant_gives_owner=False)
    fake_cluster(monkeypatch, admin, set())
    with pytest.raises(RuntimeError, match="needs SET and INHERIT on rada_owner"):
        await m.init_database(ADMIN_DSN, "rada", log=lambda *_: None, dsns={})
    assert not [s for s in admin.sent if s.startswith("create database")]


async def test_init_refuses_before_changing_anything_when_it_cannot_alter_a_role(monkeypatch):
    admin = FakeAdmin(lacking=["rada_api"])
    fake_cluster(monkeypatch, admin, set())
    with pytest.raises(RuntimeError, match="cannot alter rada_api"):
        await m.init_database(ADMIN_DSN, "rada", log=lambda *_: None, dsns={})
    assert not [s for s in admin.sent if s.startswith(("create", "alter", "grant"))]


async def test_a_password_outside_printable_ascii_is_refused_by_role_never_echoed(monkeypatch):
    password = secrets.token_urlsafe(12) + chr(0xE4)
    admin = FakeAdmin()
    fake_cluster(monkeypatch, admin, set())
    dsns = {"rada_worker": dsn("rada_worker", password)}
    with pytest.raises(ValueError, match=r"^rada_worker: ") as e:
        await m.init_database(ADMIN_DSN, "rada", log=lambda *_: None, dsns=dsns)
    assert password not in str(e.value)


def probe_names() -> tuple[str, str, str]:
    suffix = os.getpid()
    return f"zz_init_admin_{suffix}", f"zz_init_owner_{suffix}", f"zz_init_proc_{suffix}"


async def test_postgres_builds_the_same_verifier_and_stores_ours_as_given(rolled_back):
    con = rolled_back
    _, _, role = probe_names()
    password = secrets.token_urlsafe(18)
    await con.execute("set local password_encryption = 'scram-sha-256'")
    await con.execute(f"create role {role} login")
    await con.execute(await con.fetchval(m.SET_PASSWORD, role, password))
    theirs = await con.fetchval("select rolpassword from pg_authid where rolname = $1", role)
    iterations, salt = re.match(r"^SCRAM-SHA-256\$(\d+):([^$]+)\$", theirs).groups()
    assert m.scram_verifier(password, salt=base64.b64decode(salt), iterations=int(iterations)) == theirs
    ours = m.scram_verifier(password)
    await con.execute(await con.fetchval(m.SET_PASSWORD, role, ours))
    assert await con.fetchval("select rolpassword from pg_authid where rolname = $1", role) == ours


async def test_the_owner_grant_on_postgres_16_for_each_way_the_roles_were_made(rolled_back):
    con = rolled_back
    admin, owner, _ = probe_names()
    await con.execute(f"create role {admin} login createdb createrole")
    async with con.transaction():
        await con.execute(f"set local role {admin}")
        await con.execute(f"create role {owner} nologin")
        assert not await m.holds_owner(con, owner)
        await m.ensure_owner_grant(con, owner)
        assert await m.holds_owner(con, owner)
        await con.execute("reset role")
        await con.execute(f"drop role {owner}")
    async with con.transaction():
        await con.execute(f"create role {owner} nologin")
        await con.execute(f"grant {owner} to {admin}")
        await con.execute(f"set local role {admin}")
        await m.ensure_owner_grant(con, owner)
        await con.execute("reset role")
        await con.execute(f"drop role {owner}")
    await con.execute(f"create role {owner} nologin")
    await con.execute(f"grant {owner} to {admin} with inherit false, set false")
    await con.execute(f"set local role {admin}")
    with pytest.raises(RuntimeError, match=f"needs SET and INHERIT on {owner}"):
        await m.ensure_owner_grant(con, owner)


async def test_altering_a_role_needs_admin_on_it_on_postgres_16(rolled_back):
    con = rolled_back
    admin, owned, other = probe_names()
    await con.execute(f"create role {admin} login createdb createrole")
    await con.execute(f"create role {other} login")
    await con.execute(f"set local role {admin}")
    await con.execute(f"create role {owned} login")
    await m.assert_admin_of(con, [owned])
    with pytest.raises(RuntimeError, match=f"cannot alter {other}:"):
        await m.assert_admin_of(con, [owned, other, "zz_no_such_role"])
