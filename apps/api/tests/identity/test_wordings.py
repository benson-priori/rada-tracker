"""Phone-change code SMS goes out in the words staff last saved, read at send time after the issue commits;
sign-in and step-up OTPs go over email and never read SMS wordings."""

import re

import pytest

from rada.identity.errors import Unavailable
from tests.identity.conftest import EMAIL, IP, OTHER_EMAIL, OTHER_PHONE, UA, sign_in

SAVED_PHONE_CHANGE = "Rada code to move your account to this number: {code}. Never share it with anyone."


def code_in(body: str) -> str:
    m = re.search(r"[0-9]{6}", body)
    assert m is not None
    return m.group()


async def test_a_sign_in_code_goes_out_by_email_without_reading_sms_wordings(identity, email, wordings, owner):
    r = await identity.otp_send(EMAIL, IP)
    assert r.outcome == "sent" and wordings.read == []
    assert await r.send() == "sent"
    assert wordings.read == []
    body = email.sent[-1].body_text
    pair = await identity.otp_verify(EMAIL, code_in(body), "web", ip=IP, user_agent=UA)
    assert pair.kind == "web"


async def test_an_unknown_email_reads_no_wording(identity, wordings, owner):
    r = await identity.otp_send(OTHER_EMAIL, IP)
    assert r.outcome == "unknown_email" and r.send is None and wordings.read == []


async def test_a_step_up_code_goes_out_by_email_and_fails_cleanly_when_email_is_down(identity, email, wordings, owner):
    actor = await identity.actor_for((await sign_in(identity, email)).access_token, None)
    wordings.read.clear()
    assert await identity.step_up_send(actor) is None
    assert wordings.read == []
    code = code_in(email.sent[-1].body_text)
    await identity.step_up(actor, "email_code", code=code)
    sent = len(email.sent)
    email.fail_next("temporary")
    with pytest.raises(Unavailable) as e:
        await identity.step_up_send(actor)
    assert e.value.code == "email_unavailable" and len(email.sent) == sent


async def test_a_phone_change_code_goes_to_the_new_number_in_its_own_saved_words(identity, sms, email, wordings, owner):
    actor = await identity.actor_for((await sign_in(identity, email)).access_token, None)
    wordings.saved["identity.phone_change_code"] = SAVED_PHONE_CHANGE
    wordings.read.clear()
    started = await identity.phone_change_begin(actor, OTHER_PHONE)
    assert wordings.read == []
    assert await started.send() == "sent"
    sent = sms.sent[-1]
    assert sent["to"] == OTHER_PHONE and sent["body"] == SAVED_PHONE_CHANGE.format(code=code_in(sent["body"]))
    assert wordings.read == ["identity.phone_change_code"]
    profile = await identity.phone_change_complete(actor, code_in(sent["body"]))
    assert profile.phone == OTHER_PHONE


async def test_a_phone_change_code_that_cannot_render_sends_nothing(identity, sms, email, wordings, owner):
    actor = await identity.actor_for((await sign_in(identity, email)).access_token, None)
    wordings.refuse = True
    started = await identity.phone_change_begin(actor, OTHER_PHONE)
    assert await started.send() == "failed"
    assert sms.sent == []
