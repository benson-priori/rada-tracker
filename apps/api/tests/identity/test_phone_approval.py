"""The SMS a technician gets when the office approves their new phone: to the number they sign in with, in the words
staff saved, once per approved phone, and never an exception into a request that has already answered."""

import logging
from uuid import uuid4

import pytest

from rada.adapters.sms.port import SmsPermanent, SmsTemporary
from rada.core.errors import DbUnavailable
from rada.identity.phone_approval import WORDING, PhoneApprovedNotice
from rada.identity.testing import FakeSms

PHONE = "+254711222333"
SEED = (
    "Rada: the office approved your new phone. Open the Rada app on it and request a sign-in code. "
    "Your old phone is signed out."
)


def notice(store, sms, wordings) -> PhoneApprovedNotice:
    return PhoneApprovedNotice(store, sms, wordings)


async def test_the_technician_is_texted_on_the_number_they_sign_in_with_once_per_phone(store, sms, wordings):
    tech = store.seed_user("technician", phone=PHONE)
    device = uuid4()

    assert await notice(store, sms, wordings).send(tech, device) == "sent"
    assert sms.sent == [{"to": PHONE, "body": SEED, "key": f"phone_approved:{device}"}]
    assert wordings.read == [WORDING]

    assert await notice(store, sms, wordings).send(tech, device) == "sent"
    assert len(sms.sent) == 1, "a repeat for the same phone carries the same key, so the gateway sends it once"


async def test_the_words_are_the_ones_staff_saved(store, sms, wordings):
    tech = store.seed_user("technician", phone=PHONE)
    wordings.saved[WORDING] = "Rada: your new phone is approved. Request a code on it. Your old phone is signed out."

    await notice(store, sms, wordings).send(tech, uuid4())

    assert sms.sent[0]["body"] == wordings.saved[WORDING]


@pytest.mark.parametrize("status, phone", [("disabled", PHONE), ("active", None)])
async def test_a_technician_who_cannot_sign_in_by_sms_is_passed_over(store, sms, wordings, status, phone, caplog):
    tech = store.seed_user("technician", phone=phone, status=status)
    caplog.set_level(logging.WARNING, "rada.identity.phone_approval")

    assert await notice(store, sms, wordings).send(tech, uuid4()) == "undeliverable"
    assert sms.sent == [] and wordings.read == []
    assert "phone_approved_not_sent" in caplog.text and PHONE not in caplog.text


async def test_an_unknown_user_is_passed_over(store, sms, wordings):
    assert await notice(store, sms, wordings).send(uuid4(), uuid4()) == "undeliverable"
    assert sms.sent == []


@pytest.mark.parametrize(
    "error, outcome", [(SmsPermanent("blacklisted"), "undeliverable"), (SmsTemporary("down"), "provider_unavailable")]
)
async def test_a_provider_refusal_is_an_outcome_never_an_exception(store, wordings, error, outcome, caplog):
    tech = store.seed_user("technician", phone=PHONE)

    assert await notice(store, FakeSms(fail=error), wordings).send(tech, uuid4()) == outcome
    assert PHONE not in caplog.text and SEED not in caplog.text


async def test_a_wording_that_cannot_be_read_or_a_lookup_that_fails_is_logged_not_raised(store, sms, wordings, caplog):
    tech = store.seed_user("technician", phone=PHONE)
    wordings.refuse = True
    assert await notice(store, sms, wordings).send(tech, uuid4()) == "failed"

    async def down(_user):
        raise DbUnavailable()

    store.user_contact = down
    assert await notice(store, sms, wordings).send(tech, uuid4()) == "failed"
    assert sms.sent == []
    assert "phone_approved_contact_failed" in caplog.text and PHONE not in caplog.text
