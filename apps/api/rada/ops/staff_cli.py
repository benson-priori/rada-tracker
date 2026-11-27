"""`radactl staff`: how a host where nobody can sign in yet gets its office. `create` adds a staff user, `password` sets
its password, `totp` enrols its authenticator, `phone` sets where its security alerts go and `disable` retires one,
the bootstrap actor first. Each runs as the
staff user `--actor` names, or as the bootstrap actor for the very first super, through the domain calls the API would
use: the password policy, the breached-password check (which fails closed) and the procedures' permission checks and
audit all apply. The routes' step-up does not, since a shell holding the database credentials on the host is the
stronger proof. A password never travels in argv, and neither it nor the TOTP secret is logged; the provisioning URI is
printed once, to the terminal."""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Awaitable, Callable
from typing import TextIO
from uuid import UUID, uuid4

from rada.adapters import breach, totp
from rada.adapters.clock import SystemClock
from rada.adapters.errors import AdapterConfigError
from rada.core.db import Db
from rada.core.errors import Conflict, Forbidden, Invalid, NotFound, RadaError, error_code
from rada.core.settings import Settings, settings
from rada.identity import passwords, policy
from rada.identity.actor import Actor
from rada.identity.pg_store import PgIdentityStore
from rada.identity.phones import normalise_phone, phone_last3
from rada.identity.sessions import Sessions
from rada.identity.staff import Staff
from rada.identity.users import IdentityUsers, User, UserFilter

BOOTSTRAP_ACTOR = UUID("00000000-0000-4000-8000-000000000001")
REFUSALS = {
    "actor_unknown": "the --actor is not a user",
    "actor_disabled": "the --actor is disabled (the bootstrap actor is, once a real super exists: use your own id)",
    "not_staff": "the --actor is not a staff user",
    "permission_denied": "the --actor's role may not manage staff users; that needs staff_manage, which super holds",
    "user_unknown": "there is no staff user with that id",
    "email_invalid": "that is not an email address",
    "name_invalid": "the name is empty or too long",
    "email_in_use": "a user with that email already exists",
    "super_admin_cap": (
        "there are already two active supers, the most allowed, and the bootstrap actor counts until it is disabled: "
        "disable one before adding another"
    ),
    "password_missing": "no password was given; nothing was set",
    "password_mismatch": "the two passwords differ; nothing was set",
    "password_too_short": f"the password is shorter than {passwords.MIN_LENGTH} characters; nothing was set",
    "password_too_long": f"the password is longer than {passwords.MAX_LENGTH} characters; nothing was set",
    "password_contains_email": "the password contains the user's email name; nothing was set",
    "password_breached": "the password is in a known data breach; choose another. Nothing was set",
    "password_not_checkable": "the breached-password check cannot check this password; choose another. Nothing was set",
    "breach_check_unavailable": (
        "the breached-password check could not be reached, so the password was NOT set: the check fails closed "
        "rather than store a password it could not check. Try again once the host can reach it"
    ),
    "totp_present": "the user already has an authenticator; --replace issues a new one and the old one stops working",
    "totp_not_terminal": (
        "the output is not a terminal, and a pipe or file would keep the authenticator's secret: run it at a terminal, "
        "or pass --to-pipe if that is meant. Nothing was set"
    ),
    "phone_missing": "no phone was given; nothing was set",
    "phone_mismatch": "the two phones differ; nothing was set",
    "phone_invalid": "that is not a Kenyan mobile number (+254 and 9 digits, or 07... / 01...); nothing was set",
    "phone_in_use": "another user already has that phone; nothing was set",
    "last_super": "that is the last active super, and without one nobody can manage staff: add another super first",
    "self_disable": "staff cannot disable themselves; another super must do it",
    "db_unavailable": "the database could not be reached",
}


def refusal(e: RadaError, refusals: dict[str, str] = REFUSALS) -> str:
    code = error_code(e)
    return f"{refusals.get(code, 'refused')} ({code})"


def actor_id(value: str) -> UUID:
    return BOOTSTRAP_ACTOR if value == "bootstrap" else UUID(value)


def read_twice(stdin: TextIO, ask: Callable[[str], str], prompt: str, field: str) -> str:
    """At a terminal, a no-echo prompt asked twice; piped, the first line of stdin."""
    if stdin.isatty():
        value = ask(f"{prompt}: ")
        if ask("The same again: ") != value:
            raise Invalid(code=f"{field}_mismatch")
    else:
        value = stdin.readline().rstrip("\r\n")
    if not value:
        raise Invalid(code=f"{field}_missing")
    return value


def read_password(stdin: TextIO, ask: Callable[[str], str] = getpass.getpass) -> str:
    return read_twice(stdin, ask, "New password", "password")


def read_phone(stdin: TextIO, ask: Callable[[str], str] = getpass.getpass) -> str:
    """Never argv, so the number stays out of shell history; normalised to +254 here so a typo is named before the
    database is reached."""
    typed = read_twice(stdin, ask, "Phone (+254...)", "phone")
    try:
        return normalise_phone(typed)
    except ValueError:
        raise Invalid(code="phone_invalid") from None


def staff_domain(s: Settings, db: Db) -> Staff:
    store, clock = PgIdentityStore(db), SystemClock()
    from rada.adapters import email
    from rada.identity.service import on_screen_emails, totp_box_optional

    pepper = s.otp_pepper.get_secret_value().encode() if s.otp_pepper is not None else b"staff-cli-no-login-pepper"
    return Staff(
        store,
        clock,
        totp_box_optional(s),
        totp.select(s),
        breach.select(s),
        Sessions(store, clock),
        email=email.select(s, clock=clock),
        pepper=pepper,
        on_screen_emails=on_screen_emails(s),
        on_screen_all=s.otp_on_screen_all,
    )


async def acting(users: IdentityUsers, actor: UUID) -> Actor:
    """The --actor as the domain sees a signed-in staff user. Its session id names no session, so a change to the
    actor's own password through here keeps none of the actor's sessions."""
    me = await users.user_get(actor, actor)
    if "staff" not in me.kinds:
        raise Forbidden(code="not_staff")
    return Actor(me.id, "staff", session_id=uuid4(), role=me.role, kinds=me.kinds)


async def staff_user(users: IdentityUsers, actor: Actor, user: UUID) -> User:
    found = await users.user_get(actor.user_id, user)
    if "staff" not in found.kinds or found.email is None:
        raise NotFound(code="user_unknown")
    return found


async def create(args: argparse.Namespace, db: Db, s: Settings) -> int:
    user = await IdentityUsers(db).user_create(args.actor, "staff", None, args.email, args.name, args.role)
    print(f"created staff user {user} ({args.role})")
    print(f"next: radactl staff password {user} --actor ... (sign-in uses email OTP)")
    return 0


async def password(args: argparse.Namespace, db: Db, s: Settings) -> int:
    users = IdentityUsers(db)
    actor = await acting(users, args.actor)
    target = await staff_user(users, actor, args.user_id)
    await staff_domain(s, db).set_password(actor, target.id, read_password(sys.stdin), target.email)
    print(f"password set for {target.email}; every session they had is signed out")
    return 0


async def enrol(args: argparse.Namespace, db: Db, s: Settings) -> int:
    if not (sys.stdout.isatty() or args.to_pipe):
        raise Invalid(code="totp_not_terminal")
    users = IdentityUsers(db)
    actor = await acting(users, args.actor)
    target = await staff_user(users, actor, args.user_id)
    if target.has_totp and not args.replace:
        raise Conflict(code="totp_present")
    enrolment = await staff_domain(s, db).enrol_totp(actor, target.id, target.email)
    print(f"add this to {target.email}'s authenticator app now. It is shown once; clear the screen after:")
    print(enrolment.provisioning_uri)
    return 0


async def phone(args: argparse.Namespace, db: Db, s: Settings) -> int:
    """Security alerts reach a staff user on this phone. Setting one raises the security alert staff_trust_reset;
    replacing one also restarts the user's 72 hours."""
    users = IdentityUsers(db)
    target = await staff_user(users, await acting(users, args.actor), args.user_id)
    if target.phone is not None:
        print(f"this replaces the phone ending {phone_last3(target.phone)}, which then stops receiving security alerts")
    number = read_phone(sys.stdin)
    await users.staff_phone_set(args.actor, target.id, number)
    print(f"phone ending {phone_last3(number)} set for {target.email}; security alerts now reach it")
    return 0


async def disable(args: argparse.Namespace, db: Db, s: Settings) -> int:
    """`staff_manage` is super's alone, so with no active super left nobody could add, repair or disable staff."""
    users = IdentityUsers(db)
    target = await staff_user(users, await acting(users, args.actor), args.user_id)
    if target.role == "super" and target.status == "active":
        active = await users.users_list(args.actor, UserFilter(kind="staff", status="active", limit=500))
        if not any(u.role == "super" and u.id != target.id for u in active):
            raise Conflict(code="last_super")
    await users.user_set_status(args.actor, target.id, "disabled")
    print(f"disabled {target.email}; every session they had is signed out")
    return 0


def run(
    fn: Callable[[argparse.Namespace, Db, Settings], Awaitable[int]],
    refusals: dict[str, str] = REFUSALS,
    worker: bool = False,
) -> Callable[[argparse.Namespace], int]:
    """Runs `fn` on one connection as rada_api, or as rada_worker for the system's own jobs."""

    async def connected(args: argparse.Namespace) -> int:
        s = settings()
        dsn, timeout = (
            (s.db_worker_dsn, s.db_worker_statement_timeout_ms)
            if worker
            else (s.db_api_dsn, s.db_api_statement_timeout_ms)
        )
        db = await Db.connect(dsn, min_size=1, max_size=1, statement_timeout_ms=timeout)
        try:
            return await fn(args, db, s)
        finally:
            await db.close()

    def sync(args: argparse.Namespace) -> int:
        try:
            return asyncio.run(connected(args))
        except RadaError as e:
            print(f"error: {refusal(e, refusals)}", file=sys.stderr)
            return 1
        except AdapterConfigError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1

    return sync


def add_staff_commands(sub: argparse._SubParsersAction, handlers: dict) -> None:
    actor = argparse.ArgumentParser(add_help=False)
    actor.add_argument(
        "--actor",
        type=actor_id,
        required=True,
        help="your staff user id, or `bootstrap` for the very first super; checked and audited as that user",
    )
    staff = sub.add_parser(
        "staff", help="staff users: create, set a password, enrol an authenticator, set the alert phone, disable"
    )
    s = staff.add_subparsers(dest="action", required=True)
    cr = s.add_parser("create", parents=[actor], help="add a staff user; it signs in once it has a password")
    cr.add_argument("--email", required=True)
    cr.add_argument("--name", required=True)
    cr.add_argument("--role", required=True, choices=sorted(policy.STAFF_ROLES))
    pw = s.add_parser(
        "password", parents=[actor], help="set a password, read from a no-echo prompt or piped stdin, never argv"
    )
    pw.add_argument("user_id", type=UUID)
    tp = s.add_parser("totp", parents=[actor], help="enrol an authenticator app; prints its otpauth:// URI once")
    tp.add_argument("user_id", type=UUID)
    tp.add_argument("--replace", action="store_true", help="replace an authenticator the user already has")
    tp.add_argument(
        "--to-pipe", action="store_true", help="print the URI even when the output is a pipe or a file, which keeps it"
    )
    ph = s.add_parser(
        "phone", parents=[actor], help="set the phone security alerts reach, read from a no-echo prompt or piped stdin"
    )
    ph.add_argument("user_id", type=UUID)
    ds = s.add_parser(
        "disable", parents=[actor], help="disable a staff user, such as the bootstrap actor once a real super signs in"
    )
    ds.add_argument("user_id", type=actor_id)
    for action, fn in (
        ("create", create),
        ("password", password),
        ("totp", enrol),
        ("phone", phone),
        ("disable", disable),
    ):
        handlers[("staff", action)] = run(fn)
