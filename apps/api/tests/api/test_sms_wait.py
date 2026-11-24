"""A route that commits and then sends an SMS always answers how the SMS went: the outcome when it comes in time,
`pending` when it is still on its way (and it still goes), `failed` when the send raises. A failure is logged with
the subject's ids, whether it comes before the answer or after it. When the API stops, a send still on its way
gets the time left to finish, and one that cannot is logged as not sent."""

import asyncio
import logging

from rada.api.sms_wait import SmsWait, drain

log = logging.getLogger("tests.sms_wait")


async def test_an_outcome_that_comes_in_time_is_the_answer():
    async def send():
        return "undeliverable"

    assert await SmsWait(log, "x_sms_failed").status(send(), thing=1) == "undeliverable"


async def test_a_slow_send_answers_pending_and_still_finishes():
    done = []

    async def send():
        await asyncio.sleep(0.2)
        done.append(True)
        return "sent"

    wait = SmsWait(log, "x_sms_failed", wait_s=0.01)
    assert await wait.status(send(), thing=1) == "pending"
    await asyncio.gather(*wait.sending)
    assert done == [True] and not wait.sending


async def test_a_send_that_raises_answers_failed_and_is_logged(caplog):
    async def send():
        raise RuntimeError("alert write failed")

    assert await SmsWait(log, "x_sms_failed").status(send(), thing=7) == "failed"
    [failed] = [r for r in caplog.records if r.getMessage().startswith("x_sms_failed")]
    assert failed.getMessage() == "x_sms_failed thing=7" and failed.exc_info


async def test_a_send_that_raises_after_the_answer_is_logged(caplog):
    async def send():
        await asyncio.sleep(0.2)
        raise RuntimeError("alert write failed")

    wait = SmsWait(log, "x_sms_failed", wait_s=0.01)
    assert await wait.status(send(), thing=7, other="b") == "pending"
    await asyncio.gather(*wait.sending, return_exceptions=True)
    await asyncio.sleep(0)
    [failed] = [r for r in caplog.records if r.getMessage().startswith("x_sms_failed")]
    assert failed.getMessage() == "x_sms_failed thing=7 other=b" and failed.exc_info


async def test_the_stop_lets_a_send_on_its_way_finish(caplog):
    done = []

    async def send():
        await asyncio.sleep(0.1)
        done.append(True)
        return "sent"

    wait = SmsWait(log, "x_sms_failed", wait_s=0.01)
    assert await wait.status(send(), thing=1) == "pending"
    await drain(2)
    assert done == [True] and not wait.sending
    assert not [r for r in caplog.records if r.getMessage().startswith("x_sms_failed")]


async def test_a_send_that_outlasts_the_stop_is_logged_once_as_not_sent_and_cancelled(caplog):
    async def send():
        await asyncio.sleep(5)
        return "sent"

    wait = SmsWait(log, "x_sms_failed", wait_s=0.01)
    assert await wait.status(send(), thing=7) == "pending"
    [task] = wait.sending
    await drain(0.05)
    await asyncio.wait([task])
    await asyncio.sleep(0)
    assert task.cancelled() and not wait.sending
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith("x_sms_failed")] == [
        "x_sms_failed thing=7 reason=stopped"
    ]
