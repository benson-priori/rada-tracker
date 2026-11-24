"""The API and the phone apps judge a PIN the same way: both run the shared vectors."""

import json
from pathlib import Path

import pytest

from rada.identity.pins import hash_pin, is_easy_pin, pin_problem, verify_pin

VECTORS = json.loads(
    (
        Path(__file__).resolve().parents[4] / "apps" / "frontend" / "packages" / "contracts" / "vectors" / "pins.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("pin", VECTORS["easy"])
def test_repeats_sequences_and_years_are_too_easy(pin):
    assert is_easy_pin(pin) and pin_problem(pin) == "pin_too_easy"


@pytest.mark.parametrize("pin", VECTORS["fine"])
def test_other_four_digit_pins_are_fine(pin):
    assert not is_easy_pin(pin) and pin_problem(pin) is None


@pytest.mark.parametrize("pin", VECTORS["invalid"])
def test_anything_but_four_ascii_digits_is_invalid(pin):
    assert pin_problem(pin) == "pin_invalid"


def test_every_year_from_1900_to_2099_is_too_easy_and_the_neighbours_are_not_for_that_reason():
    assert all(is_easy_pin(str(year)) for year in range(1900, 2100))
    assert not is_easy_pin("1899") and not is_easy_pin("2100")


async def test_a_pin_is_kept_only_as_a_salted_argon2id_hash():
    pin = VECTORS["fine"][0]
    first, second = await hash_pin(pin), await hash_pin(pin)
    assert first.startswith("$argon2id$") and second.startswith("$argon2id$") and first != second
    assert pin not in first
    assert await verify_pin(first, pin) and not await verify_pin(first, VECTORS["fine"][1])
    assert not await verify_pin("not a hash", pin)
