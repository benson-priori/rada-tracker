"""Db.call must only accept schema.function identifiers. Enforces REVIEW R1.6 (threat-model delta 4)."""

import pytest

from rada.core.db import Db, fn_name_ok


@pytest.mark.parametrize(
    "name,ok",
    [
        ("identity.otp_issue", True),
        ("core.operating_day", True),
        ("identity.otp_issue; drop table identity.users", False),
        ("identity.otp_issue()", False),
        ("Identity.Otp_Issue", False),
        ("otp_issue", False),
        ("a.b.c", False),
        ("identity.", False),
        ("", False),
        ("identity.otp issue", False),
    ],
)
def test_fn_name_ok(name, ok):
    assert fn_name_ok(name) is ok


async def test_db_call_rejects_non_identifier_names():
    db = Db(pool=None)
    with pytest.raises(ValueError):
        await db.call("identity.otp_issue; drop table identity.users")
