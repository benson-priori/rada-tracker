"""The email mask the PIN screens are told to show, and the PIN status that carries it to the phone.

The mask is a fixed width and reveals leading characters only, so neither the length of the local part nor the
numeric suffix or `+tag` at the end of it ever leaves the server.
"""

import pytest

from rada.identity.masking import MASK, mask_email
from tests.identity.conftest import EMAIL, IP, PHONE, UA, sign_in


@pytest.mark.parametrize(
    ("address", "masked"),
    [
        ("a@example.com", "***@example.com"),
        ("jo@example.com", "j***@example.com"),
        ("ann@example.com", "a***@example.com"),
        ("john@example.com", "j***@example.com"),
        ("alice@example.com", "al***@example.com"),
        ("josephine.wanjiku@company.co.ke", "jo***@company.co.ke"),
        ("owner@rada.example", "ow***@rada.example"),
    ],
)
def test_the_mask_reveals_leading_characters_band_by_band(address, masked):
    """One character of a local part of two to four, two from five up, and none at all from a single character."""
    assert mask_email(address) == masked


def test_a_subaddress_tag_and_a_numeric_suffix_stay_hidden():
    """The `+tag` and the digits that tell two addresses at one provider apart are at the end, which is why nothing
    trailing is ever revealed."""
    assert mask_email("john+rada@gmail.com") == "jo***@gmail.com"
    assert mask_email("john1@gmail.com") == mask_email("john2@gmail.com") == "jo***@gmail.com"


def test_a_non_ascii_local_part_is_counted_in_characters():
    assert mask_email("jaél@example.com") == "j***@example.com"
    assert mask_email("élodie.müller@example.com") == "él***@example.com"


def test_the_mask_never_shows_how_long_the_local_part_is():
    assert mask_email("abcde@example.com") == mask_email("abcdefghijklmnop@example.com") == "ab***@example.com"
    assert mask_email("a@example.com").count("*") == len(MASK) == 3


def test_an_address_the_rule_cannot_split_masks_to_nothing_at_all():
    for odd in ("", "owner", "@example.com", "owner@"):
        assert mask_email(odd) == MASK
    assert mask_email("odd@local@example.com") == "od***@example.com"


async def test_pin_status_names_the_code_address_masked(identity, email, owner):
    """What the change-PIN screen reads before it asks for a code: whether a PIN is set, and the address the code
    goes to, already masked."""
    actor = await identity.actor_for((await sign_in(identity, email)).access_token, None)
    status = await identity.pin_status(actor)
    assert not status.is_set
    assert status.code_email == "ow***@rada.example"
    assert EMAIL not in str(status)


async def test_a_user_with_no_email_address_has_no_code_address(identity, store):
    user = store.seed_user("owner_user", phone=PHONE)
    pair = await identity.sessions.create(user, "web", device_id=None, trusted=False, ip=IP, user_agent=UA)
    actor = await identity.actor_for(pair.access_token, None)
    assert (await identity.pin_status(actor)).code_email is None
