"""The API and the web apps normalise a phone number the same way: both run the shared vectors."""

import json
from pathlib import Path

import pytest

from rada.identity.phones import normalise_phone

VECTORS = json.loads(
    (
        Path(__file__).resolve().parents[4] / "apps" / "frontend" / "packages" / "contracts" / "vectors" / "phones.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize(("raw", "expected"), sorted(VECTORS["valid"].items()))
def test_a_kenyan_mobile_in_any_common_form_becomes_e164(raw, expected):
    assert normalise_phone(raw) == expected


@pytest.mark.parametrize("raw", VECTORS["invalid"])
def test_anything_else_is_refused(raw):
    with pytest.raises(ValueError, match="phone_invalid"):
        normalise_phone(raw)
