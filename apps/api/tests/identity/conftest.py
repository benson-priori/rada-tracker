import base64
from uuid import uuid4

import pytest
from pydantic import SecretStr

from rada.adapters.sms.wording import RenderRefused, SeedWordings, Template, validate
from rada.adapters.totp import port as totp
from rada.core.settings import Settings
from rada.identity import passwords
from rada.identity.memory_store import MemoryIdentityStore
from rada.identity.secretbox import SecretBox
from rada.identity.service import Identity
from rada.identity.testing import FakeBreachChecker, FakeClock, FakeSms

PHONE = "+254712345678"
OTHER_PHONE = "+254722000111"
STAFF_EMAIL = "mercy@rada.example"
STAFF_PASSWORD = "a long staff passphrase 2026"
TOTP_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode()
IP = "41.90.1.2"
UA = "pytest/1.0"


class StoredWordings:
    """The `Wordings` reader over the words staff saved, by key, else the seed. It records every key read, and
    `refuse` makes every read fail as a key outside the catalogue would."""

    def __init__(self) -> None:
        self.saved: dict[str, str] = {}
        self.read: list[str] = []
        self.refuse = False

    async def template(self, key: str) -> Template:
        self.read.append(key)
        if self.refuse:
            raise RenderRefused("no wording for this template", "template_unknown")
        if key in self.saved:
            return validate(key, self.saved[key])
        return await SeedWordings().template(key)


def settings_for_tests() -> Settings:
    return Settings(
        otp_pepper=SecretStr("pepper-for-tests-only-0123456789"), totp_key=SecretStr(TOTP_KEY), _env_file=None
    )


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def sms():
    return FakeSms()


@pytest.fixture
def store(clock):
    return MemoryIdentityStore(clock)


@pytest.fixture
def breach():
    return FakeBreachChecker()


@pytest.fixture
def wordings():
    return StoredWordings()


@pytest.fixture
def identity(store, sms, clock, breach, wordings):
    return Identity(store, sms, settings_for_tests(), clock=clock, breach_checker=breach, wordings=wordings)


@pytest.fixture
def tenant():
    return uuid4()


@pytest.fixture
def owner(store, tenant):
    return store.seed_user("owner_user", phone=PHONE, memberships=[(tenant, "owner", None)])


@pytest.fixture
def staff_secret():
    return totp.generate_secret()


@pytest.fixture
def staff(store, staff_secret):
    box = SecretBox.from_setting(TOTP_KEY)
    uid = uuid4()
    return store.seed_user(
        "staff",
        email=STAFF_EMAIL,
        role="ops",
        user_id=uid,
        password_hash=passwords.hash_password(STAFF_PASSWORD),
        totp_secret_enc=box.encrypt(staff_secret, uid.bytes),
    )


async def sign_in(identity, sms, phone=PHONE, client="web", **kw):
    r = await identity.otp_send(phone, IP)
    assert r.outcome == "sent" and r.send is not None
    await r.send()
    code = sms.sent[-1]["body"].split("Rada code: ")[1][:6]
    return await identity.otp_verify(phone, code, client, ip=IP, user_agent=UA, **kw)
