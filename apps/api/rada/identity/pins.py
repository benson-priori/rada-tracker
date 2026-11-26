import asyncio
import re
from itertools import pairwise

from argon2 import exceptions as argon2_exceptions

from rada.identity.passwords import HASHER

PIN_PATTERN = r"^[0-9]{4}$"
_PIN = re.compile(PIN_PATTERN, re.ASCII)


def is_easy_pin(pin: str) -> bool:
    """Every step +1 or every step -1 (wrapping 9 to 0), the first pair repeated (0000, 1212), or a year 1900 to
    2099. Mirrors `isEasyPin` in packages/contracts; both pass `vectors/pins.json`."""
    digits = [int(c) for c in pin]
    steps = {(b - a) % 10 for a, b in pairwise(digits)}
    return steps in ({1}, {9}) or pin[:2] == pin[2:] or 1900 <= int(pin) <= 2099


def pin_problem(pin: str) -> str | None:
    if not _PIN.fullmatch(pin):
        return "pin_invalid"
    if is_easy_pin(pin):
        return "pin_too_easy"
    return None


async def hash_pin(pin: str) -> str:
    return await asyncio.to_thread(HASHER.hash, pin)


def _verify(stored_hash: str, pin: str) -> bool:
    try:
        return HASHER.verify(stored_hash, pin)
    except (
        argon2_exceptions.VerifyMismatchError,
        argon2_exceptions.VerificationError,
        argon2_exceptions.InvalidHashError,
    ):
        return False


async def verify_pin(stored_hash: str, pin: str) -> bool:
    return await asyncio.to_thread(_verify, stored_hash, pin)
