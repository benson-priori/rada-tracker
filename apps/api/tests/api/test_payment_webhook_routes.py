"""Safaricom's Daraja callbacks through `create_app` against the published procedures: each door's path secret and
origin, the ack in Daraja's shape, a repeated confirmation stored as evidence, every URL the registering host prints
opening its door, and no door at all unless `RADA_PAYMENT_SOURCES` names daraja. Secrets are made per run, never kept
on disk."""

import json
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from rada.adapters.payments.daraja import billing_path_secret, c2b_path_secret, callback_urls
from rada.api.app import create_app
from rada.identity.testing import FakeSms
from tests.identity.conftest import settings_for_tests

DARAJA_IP = {"X-Real-IP": "196.201.214.200"}
ELSEWHERE = {"X-Real-IP": "8.8.8.8"}
SHORTCODE = "600100"


def daraja_settings(**update):
    key = secrets.token_urlsafe(32)
    base = {
        "payment_sources": ["daraja"],
        "daraja_consumer_key": SecretStr(secrets.token_hex(16)),
        "daraja_consumer_secret": SecretStr(secrets.token_hex(16)),
        "daraja_webhook_key": SecretStr(key),
        "daraja_callback_base_url": "https://api.rada.example",
    }
    return settings_for_tests().model_copy(update={**base, **update}), key


@pytest.fixture
async def daraja(api_db):
    async def build(**update):
        s, key = daraja_settings(**update)
        app = create_app(s, api_db, otp_sms=FakeSms(), notice_sms=FakeSms())
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 40000))
        return httpx.AsyncClient(transport=transport, base_url="http://rada.test"), s, key

    return build


def confirmation(trans_id: str) -> bytes:
    return json.dumps(
        {
            "TransactionType": "Pay Bill",
            "TransID": trans_id,
            "TransTime": "20261102101500",
            "TransAmount": "50.00",
            "BusinessShortCode": SHORTCODE,
            "BillRefNumber": "KDM295M",
            "MSISDN": "254712345678",
            "FirstName": "Test",
        }
    ).encode()


async def test_a_confirmation_from_daraja_is_stored_judged_and_acked_in_darajas_shape(daraja, admin):
    client, _, key = await daraja()
    trans_id = f"QG{uuid4().hex[:8].upper()}"
    async with client:
        url = f"/payments/c2b/{SHORTCODE}/{c2b_path_secret(key, SHORTCODE)}"
        first = await client.post(url, content=confirmation(trans_id), headers=DARAJA_IP)
        again = await client.post(url, content=confirmation(trans_id), headers=DARAJA_IP)
        check = await client.post(f"{url}/validate", content=confirmation(trans_id), headers=DARAJA_IP)
    assert first.status_code == again.status_code == 200
    assert first.json() == again.json() == {"ResultCode": 0, "ResultDesc": "Success"}
    assert check.json() == {"ResultCode": "0", "ResultDesc": "Accepted"}
    rows = await admin.fetch("select source, peer, trans_id from payments.inbox where trans_id = $1", trans_id)
    assert [(r["source"], r["peer"]) for r in rows] == [("daraja_c2b", "196.201.214.200")] * 2


@pytest.mark.parametrize("door, sign", [("c2b", c2b_path_secret), ("billing", billing_path_secret)])
@pytest.mark.parametrize(
    "path_shortcode, status, error", [(SHORTCODE, "parsed", None), ("600200", "mismatch", "shortcode_mismatch")]
)
async def test_a_body_paid_to_another_shortcode_than_its_door_is_kept_as_a_mismatch_and_acked(
    daraja, admin, door, sign, path_shortcode, status, error
):
    client, _, key = await daraja()
    body = confirmation(f"QG{uuid4().hex[:8].upper()}")
    async with client:
        url = f"/payments/{door}/{path_shortcode}/{sign(key, path_shortcode)}"
        r = await client.post(url, content=body, headers=DARAJA_IP)
    assert r.json() == {"ResultCode": 0, "ResultDesc": "Success"}
    row = await admin.fetchrow("select source, status, error from payments.inbox where raw = $1", body)
    assert tuple(row) == (f"daraja_{door}", status, error)


@pytest.mark.parametrize(
    "headers, door, secret_of",
    [
        (ELSEWHERE, "c2b", "right"),
        (DARAJA_IP, "c2b", "wrong"),
        (DARAJA_IP, "c2b", "other"),
        (DARAJA_IP, "billing", "right"),
    ],
)
async def test_a_wrong_origin_or_secret_is_404_and_stores_nothing(daraja, admin, headers, door, secret_of):
    client, _, key = await daraja()
    secret = {
        "right": c2b_path_secret(key, SHORTCODE),
        "wrong": secrets.token_hex(32),
        "other": c2b_path_secret(key, "600200"),
    }[secret_of]
    trans_id = f"QG{uuid4().hex[:8].upper()}"
    async with client:
        r = await client.post(f"/payments/{door}/{SHORTCODE}/{secret}", content=confirmation(trans_id), headers=headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert await admin.fetchval("select count(*) from payments.inbox where raw = $1", confirmation(trans_id)) == 0


async def test_every_url_the_registering_host_prints_opens_its_door(daraja):
    client, s, key = await daraja()
    urls = callback_urls(s.daraja_callback_base_url, key, c2b=[SHORTCODE], billing=[SHORTCODE])
    async with client:
        answers = {
            label: await client.post(
                urlsplit(url).path, content=confirmation(f"QG{uuid4().hex[:8].upper()}"), headers=DARAJA_IP
            )
            for label, url in urls
        }
    assert {label: r.status_code for label, r in answers.items()} == {label: 200 for label, _ in urls}
    assert len(answers) == 7


async def test_with_no_key_every_door_is_404(daraja):
    client, _, _ = await daraja(daraja_webhook_key=None)
    paths = [
        f"/payments/c2b/{SHORTCODE}/{secrets.token_hex(32)}",
        f"/payments/billing/{SHORTCODE}/{secrets.token_hex(32)}",
        f"/payments/pull/{secrets.token_hex(32)}",
        f"/payments/status/result/{secrets.token_hex(32)}",
        f"/payments/status/timeout/{secrets.token_hex(32)}",
    ]
    async with client:
        answers = [(await client.post(path, headers=DARAJA_IP)).status_code for path in paths]
    assert answers == [404] * len(paths)


async def test_with_payments_off_no_door_exists(api_db):
    s = settings_for_tests().model_copy(update={"payment_sources": ["none"]})
    app = create_app(s, api_db, otp_sms=FakeSms(), notice_sms=FakeSms())
    assert not [r for r in app.routes if getattr(r, "path", "").startswith(("/payments/c2b", "/payments/status"))]
    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 40000))
    async with httpx.AsyncClient(transport=transport, base_url="http://rada.test") as client:
        r = await client.post(f"/payments/c2b/{SHORTCODE}/anything", headers=DARAJA_IP)
    assert r.status_code == 404
