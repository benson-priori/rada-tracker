"""Identity's code SMS go out in the words staff last saved, read at send time: the sign-in code, the step-up code
and the phone-change code. The wording is read only once the issue has committed and the send runs, so a known and
an unknown phone take the same path in the request, and a wording that cannot render sends nothing."""

import re

import pytest

from rada.adapters.sms.wording import CATALOGUE
from rada.identity.errors import Unavailable
from tests.identity.conftest import IP, OTHER_PHONE, PHONE, UA, sign_in

SAVED_SIGN_IN = "Rada sign-in code {code}. It lasts 5 minutes. Never share it with anyone."
SAVED_STEP_UP = "Rada code to confirm a change: {code}. Never share it with anyone."
SAVED_PHONE_CHANGE = "Rada code to move your account to this number: {code}. Never share it with anyone."


def code_in(body: str) -> str:
    return re.search(r"[0-9]{6}", body).group()


async def test_a_sign_in_code_goes_out_in_the_saved_words_read_only_when_it_sends(identity, sms, wordings, owner):
    wordings.saved["identity.sign_in_code"] = SAVED_SIGN_IN
    r = await identity.otp_send(PHONE, IP)
    assert r.outcome == "sent" and wordings.read == []
    assert await r.send() == "sent"
    body = sms.sent[-1]["body"]
    assert body == SAVED_SIGN_IN.format(code=code_in(body)) and wordings.read == ["identity.sign_in_code"]
    pair = await identity.otp_verify(PHONE, code_in(body), "web", ip=IP, user_agent=UA)
    assert pair.kind == "web"


async def test_an_unknown_phone_reads_no_wording(identity, wordings, owner):
    r = await identity.otp_send(OTHER_PHONE, IP)
    assert r.outcome == "unknown_phone" and r.send is None and wordings.read == []


async def test_a_sign_in_code_that_cannot_render_sends_nothing(identity, sms, wordings, owner):
    wordings.refuse = True
    r = await identity.otp_send(PHONE, IP)
    assert await r.send() == "failed"
    assert sms.sent == []


async def test_a_step_up_code_goes_out_in_its_own_saved_words_never_the_sign_in_ones(identity, sms, wordings, owner):
    actor = await identity.actor_for((await sign_in(identity, sms)).access_token, None)
    wordings.saved["identity.sign_in_code"] = SAVED_SIGN_IN
    wordings.read.clear()
    assert await identity.step_up_send(actor) == "sent"
    seeded = sms.sent[-1]["body"]
    assert seeded == CATALOGUE["identity.step_up_code"].seed.format(code=code_in(seeded))
    assert wordings.read == ["identity.step_up_code"]
    await identity.step_up(actor, "sms_code", code=code_in(seeded))
    wordings.saved["identity.step_up_code"] = SAVED_STEP_UP
    assert await identity.step_up_send(actor) == "sent"
    body = sms.sent[-1]["body"]
    assert body == SAVED_STEP_UP.format(code=code_in(body))


async def test_a_step_up_code_that_cannot_render_is_unavailable_and_sends_nothing(identity, sms, wordings, owner):
    actor = await identity.actor_for((await sign_in(identity, sms)).access_token, None)
    sent = len(sms.sent)
    wordings.refuse = True
    with pytest.raises(Unavailable) as e:
        await identity.step_up_send(actor)
    assert e.value.code == "sms_unavailable" and len(sms.sent) == sent


async def test_a_phone_change_code_goes_to_the_new_number_in_its_own_saved_words(identity, sms, wordings, owner):
    actor = await identity.actor_for((await sign_in(identity, sms)).access_token, None)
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
