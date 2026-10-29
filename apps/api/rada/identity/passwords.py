import asyncio
import unicodedata
from functools import lru_cache

from argon2 import PasswordHasher, exceptions as argon2_exceptions
from argon2.low_level import Type

TIME_COST = 3
MEMORY_COST_KIB = 65536
PARALLELISM = 1
HASH_LEN = 32
SALT_LEN = 16
MIN_LENGTH = 12
MAX_LENGTH = 128

HASHER = PasswordHasher(
    time_cost=TIME_COST,
    memory_cost=MEMORY_COST_KIB,
    parallelism=PARALLELISM,
    hash_len=HASH_LEN,
    salt_len=SALT_LEN,
    type=Type.ID,
)


def normalise(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


def policy_error(password: str, email: str | None = None) -> str | None:
    p = normalise(password)
    if len(p) < MIN_LENGTH:
        return "password_too_short"
    if len(p) > MAX_LENGTH:
        return "password_too_long"
    if email:
        local = email.split("@", 1)[0].lower()
        if len(local) >= 4 and local in p.lower():
            return "password_contains_email"
    return None


def hash_password(password: str) -> str:
    return HASHER.hash(normalise(password))


def verify_password(stored_hash: str, password: str) -> tuple[bool, bool]:
    try:
        HASHER.verify(stored_hash, normalise(password))
    except (
        argon2_exceptions.VerifyMismatchError,
        argon2_exceptions.VerificationError,
        argon2_exceptions.InvalidHashError,
    ):
        return False, False
    return True, HASHER.check_needs_rehash(stored_hash)


@lru_cache
def dummy_hash() -> str:
    return HASHER.hash("rada-dummy-password-never-accepted-0000")


async def verify_password_async(stored_hash: str | None, password: str) -> tuple[bool, bool]:
    target = stored_hash if stored_hash else dummy_hash()
    ok, rehash = await asyncio.to_thread(verify_password, target, password)
    if not stored_hash:
        return False, False
    return ok, rehash


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)
