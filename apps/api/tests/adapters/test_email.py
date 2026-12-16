"""Unit tests for the AWS SES email adapter, SigV4 signing, fake adapter, and safe OTP templates."""

import json
from datetime import UTC, datetime

import httpx
import pytest

from rada.adapters.email import (
    EmailIndeterminate,
    EmailPermanent,
    EmailServiceRefused,
    EmailTemporary,
    FakeEmailGateway,
    SesEmailGateway,
    recipient_hash,
    render_otp_email,
    render_password_link_email,
    select,
    ses_host,
    sign_aws_v4,
    with_retry,
)
from rada.adapters.errors import AdapterConfigError
from rada.core.settings import Settings
from rada.identity.testing import FakeClock


def test_render_password_link_email_escapes_and_carries_the_link_once_per_body():
    link = "https://office.rada.example/set-password#rada_pl_" + "a" * 43
    subject, text, html_body = render_password_link_email(link, name='<b onclick="x">Frank</b>', ttl_hours=24)
    assert "password" in subject.lower()
    assert f"Set your Rada Office password: {link}" in text and "expires in 24 hours" in text
    assert text.count(link) == 1 and len(text.split()) < 30
    assert html_body.count(link) == 1 and html_body.count(f'href="{link}"') == 1
    assert "<b onclick" not in html_body and "&lt;b onclick=&quot;x&quot;&gt;Frank&lt;/b&gt;" in html_body
    assert "<img" not in html_body and "<script" not in html_body
    _, nameless, _ = render_password_link_email(link, name=None, ttl_hours=24)
    assert nameless.splitlines()[0] == "Hello,"


def test_render_otp_email_escapes_and_contains_code():
    subject, text, html_body = render_otp_email("123456", purpose="sign_in", ttl_minutes=10)
    assert "sign-in code" in subject
    assert "123456" in text and "10 minutes" in text
    for d in "123456":
        assert f">{d}<" in html_body
    _, _, escaped_html = render_otp_email("<script>", purpose="step_up", ttl_minutes=5)
    assert "<script>" not in escaped_html and "&lt;" in escaped_html and "&gt;" in escaped_html


def test_recipient_hash_never_exposes_raw_email():
    h1 = recipient_hash("Owner@Rada.Example")
    h2 = recipient_hash("  owner@rada.example ")
    assert h1 == h2 and len(h1) == 12
    assert "owner" not in h1 and "rada" not in h1


def test_ses_host_validates_region():
    assert ses_host("eu-west-1") == "email.eu-west-1.amazonaws.com"
    assert ses_host("US-EAST-1") == "email.us-east-1.amazonaws.com"
    with pytest.raises(AdapterConfigError):
        ses_host("not-a-region")


def test_sign_aws_v4_produces_expected_auth_header_structure():
    headers = sign_aws_v4(
        method="POST",
        host="email.eu-west-1.amazonaws.com",
        path="/v2/email/outbound-emails",
        body=b'{"ok":true}',
        region="eu-west-1",
        service="ses",
        access_key_id="AKIAEXAMPLE123",
        secret_access_key="secret-key-example",
        now=datetime(2026, 11, 26, 12, 0, 0, tzinfo=UTC),
        content_type="application/json",
    )
    assert headers["X-Amz-Date"] == "20261126T120000Z"
    assert len(headers["X-Amz-Content-Sha256"]) == 64
    assert headers["Authorization"].startswith(
        "AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE123/20261126/eu-west-1/ses/aws4_request, "
        "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date, Signature="
    )


async def test_ses_gateway_sends_sigv4_request_and_returns_message_id():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"MessageId": "ses-msg-001"})

    clock = FakeClock(datetime(2026, 11, 26, 12, 0, 0, tzinfo=UTC))
    gw = SesEmailGateway(
        region="eu-west-1",
        access_key_id="AKIAEXAMPLE123",
        secret_access_key="secret-key-example",
        sender_email="noreply@rada.example",
        sender_name="Rada",
        clock=clock,
        transport=httpx.MockTransport(handler),
    )
    try:
        res = await gw.send("owner@rada.example", "Code", "Code 123456", "<p>123456</p>", "otp:test:1")
    finally:
        await gw.aclose()

    assert res.provider_id == "ses-msg-001" and res.accepted is True
    assert len(seen) == 1
    req = seen[0]
    assert str(req.url) == "https://email.eu-west-1.amazonaws.com/v2/email/outbound-emails"
    assert req.headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE123/")
    assert req.headers["X-Amz-Date"] == "20261126T120000Z"
    body = json.loads(req.content)
    assert body["FromEmailAddress"] == "Rada <noreply@rada.example>"
    assert body["Destination"] == {"ToAddresses": ["owner@rada.example"]}
    assert body["Content"]["Simple"]["Subject"]["Data"] == "Code"


async def test_ses_gateway_classifies_temporary_permanent_and_indeterminate_errors():
    responses = [
        httpx.Response(429, headers={"x-amzn-errortype": "TooManyRequestsException"}, json={"message": "slow"}),
        httpx.Response(400, headers={"x-amzn-errortype": "BadRequestException"}, json={"message": "bad"}),
        httpx.Response(500, json={"message": "server err"}),
    ]
    gw = SesEmailGateway(
        region="eu-west-1",
        access_key_id="AKIAEXAMPLE123",
        secret_access_key="secret-key-example",
        sender_email="noreply@rada.example",
        transport=httpx.MockTransport(lambda _req: responses.pop(0)),
    )
    try:
        with pytest.raises(EmailTemporary):
            await gw.send("owner@rada.example", "S", "T", "<p>H</p>", "k1")
        with pytest.raises(EmailPermanent):
            await gw.send("owner@rada.example", "S", "T", "<p>H</p>", "k2")
        with pytest.raises(EmailIndeterminate):
            await gw.send("owner@rada.example", "S", "T", "<p>H</p>", "k3")
    finally:
        await gw.aclose()


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (403, "UnrecognizedClientException"),
        (403, "InvalidSignatureException"),
        (403, "AccessDeniedException"),
        (400, "AccountSuspendedException"),
        (400, "MailFromDomainNotVerifiedException"),
        (400, "MessageRejected"),
        (400, ""),
    ],
)
async def test_a_refusal_of_rada_itself_never_blames_the_address(status, error_type):
    sends = []

    def refuse(request):
        sends.append(request)
        return httpx.Response(status, headers={"x-amzn-errortype": error_type}, json={"message": "no"})

    ses = SesEmailGateway(
        region="eu-west-1",
        access_key_id="AKIAEXAMPLE123",
        secret_access_key="secret-key-example",
        sender_email="noreply@rada.example",
        transport=httpx.MockTransport(refuse),
    )
    gw = with_retry(ses)
    try:
        with pytest.raises(EmailServiceRefused):
            await gw.send("owner@rada.example", "S", "T", "<p>H</p>", "k1")
        assert len(sends) == 1
        health = await gw.healthcheck()
        assert not health.ok and (error_type or "no reason given") in health.detail
    finally:
        await gw.aclose()


async def test_ses_gateway_healthcheck_reads_account_sending_enabled():
    gw = SesEmailGateway(
        region="eu-west-1",
        access_key_id="AKIAEXAMPLE123",
        secret_access_key="secret-key-example",
        sender_email="noreply@rada.example",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"SendingEnabled": True})),
    )
    try:
        health = await gw.healthcheck()
        assert health.ok and health.adapter == "ses"
    finally:
        await gw.aclose()


async def test_fake_gateway_idempotency_and_failure_injection():
    gw = FakeEmailGateway()
    r1 = await gw.send("owner@rada.example", "Subj", "Body", "<p>Body</p>", "k-1")
    r2 = await gw.send("owner@rada.example", "Subj", "Body", "<p>Body</p>", "k-1")
    assert r1 == r2 and len(gw.sent) == 1
    gw.fail_next("temporary", times=1)
    with pytest.raises(EmailTemporary):
        await gw.send("owner@rada.example", "Subj", "Body", "<p>Body</p>", "k-2")


def test_select_requires_ses_settings():
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(email_gateway="ses", _env_file=None))
    assert e.value.code == "missing_setting"
