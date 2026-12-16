"""AWS SES v2 email adapter over async httpx with stdlib AWS Signature Version 4.

Uses HTTPS on port 443 (`POST /v2/email/outbound-emails` and `GET /v2/email/account`), fitting Rada's
443-only egress allowlist with zero extra runtime dependencies. Never logs raw email addresses or bodies.
"""

import hashlib
import hmac
import json
import logging
import re
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import formataddr
from urllib.parse import quote

import httpx

from rada.adapters import http
from rada.adapters.clock import SystemClock
from rada.adapters.clock.port import Clock
from rada.adapters.email.port import (
    ERRORS,
    EmailError,
    EmailIndeterminate,
    EmailResult,
    EmailServiceRefused,
    EmailTemporary,
    one_line,
    recipient_hash,
    validate_body,
    validate_email,
    validate_idempotency_key,
    validate_subject,
)
from rada.adapters.errors import AdapterConfigError, HealthResult

log = logging.getLogger("rada.adapters.email.ses")

_REGION = re.compile(r"^[a-z]{2}(?:-[a-z]+)+-\d+$")
SERVICE = "ses"
SEND_PATH = "/v2/email/outbound-emails"
ACCOUNT_PATH = "/v2/email/account"

_TEMPORARY_ERROR_TYPES = frozenset({"TooManyRequestsException", "LimitExceededException", "SendingPausedException"})
_ADDRESS_ERROR_TYPE = "BadRequestException"


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _signing_key(secret_access_key: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = _hmac_sha256(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def sign_aws_v4(
    *,
    method: str,
    host: str,
    path: str,
    body: bytes,
    region: str,
    service: str,
    access_key_id: str,
    secret_access_key: str,
    now: datetime,
    content_type: str | None = None,
) -> dict[str, str]:
    """Build AWS Signature Version 4 headers for a single request."""
    utc_now = now.astimezone(UTC)
    amz_date = utc_now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = utc_now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()

    headers_to_sign: dict[str, str] = {
        "host": host,
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }
    if content_type:
        headers_to_sign["content-type"] = content_type

    sorted_keys = sorted(headers_to_sign)
    canonical_headers = "".join(f"{k}:{headers_to_sign[k].strip()}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)
    canonical_uri = quote(path, safe="/-_.~")
    canonical_request = "\n".join([method.upper(), canonical_uri, "", canonical_headers, signed_headers, payload_hash])
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    signature = hmac.new(
        _signing_key(secret_access_key, date_stamp, region, service),
        string_to_sign.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    auth_header = (
        f"AWS4-HMAC-SHA256 Credential={access_key_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    out = {
        "X-Amz-Date": amz_date,
        "X-Amz-Content-Sha256": payload_hash,
        "Authorization": auth_header,
    }
    if content_type:
        out["Content-Type"] = content_type
    return out


def ses_host(region: str) -> str:
    clean = (region or "").strip().lower()
    if not _REGION.fullmatch(clean):
        raise AdapterConfigError(
            "bad_region",
            f"RADA_AWS_REGION must be an AWS region such as eu-west-1, got {region!r}",
        )
    return f"email.{clean}.amazonaws.com"


def _ses_error_type(response: httpx.Response) -> str:
    raw = response.headers.get("x-amzn-errortype", "")
    if raw:
        return raw.split(":", 1)[0].strip()
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, Mapping):
        for key in ("__type", "code", "Code"):
            val = payload.get(key)
            if isinstance(val, str) and val:
                return val.rsplit("#", 1)[-1].split(":", 1)[0].strip()
    return ""


def _raise_if_refused(response: httpx.Response, error_type: str) -> None:
    """Raise when SES refused Rada rather than the message: only its bad-request answer is about the address."""
    status = response.status_code
    if 400 <= status < 500 and status not in http.RETRYABLE_STATUS and error_type != _ADDRESS_ERROR_TYPE:
        raise EmailServiceRefused(
            f"http_{status}",
            f"SES refused Rada's request: {error_type or 'no reason given'} (HTTP {status})",
            detail={"status": status, "error_type": error_type},
        )


class SesEmailGateway:
    name = "ses"

    def __init__(
        self,
        *,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        sender_email: str,
        sender_name: str = "Rada",
        clock: Clock | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.region = (region or "").strip().lower()
        self.host = ses_host(self.region)
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.sender_email = validate_email(sender_email)
        self.sender_name = one_line(sender_name or "Rada") or "Rada"
        self.clock = clock or SystemClock()
        self.client = http.client(
            f"https://{self.host}",
            frozenset({self.host}),
            headers={"Accept": "application/json"},
            transport=transport,
        )

    def _from_address(self) -> str:
        return formataddr((self.sender_name, self.sender_email))

    async def aclose(self) -> None:
        await self.client.aclose()

    async def send(
        self,
        to_email: str,
        subject: str,
        body_text: str,
        body_html: str,
        idempotency_key: str,
    ) -> EmailResult:
        to = validate_email(to_email)
        subj = validate_subject(subject)
        text = validate_body(body_text, "text")
        html_body = validate_body(body_html, "html")
        validate_idempotency_key(idempotency_key)

        payload = {
            "FromEmailAddress": self._from_address(),
            "Destination": {"ToAddresses": [to]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": subj, "Charset": "UTF-8"},
                    "Body": {
                        "Text": {"Data": text, "Charset": "UTF-8"},
                        "Html": {"Data": html_body, "Charset": "UTF-8"},
                    },
                }
            },
        }
        raw_body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = sign_aws_v4(
            method="POST",
            host=self.host,
            path=SEND_PATH,
            body=raw_body,
            region=self.region,
            service=SERVICE,
            access_key_id=self.access_key_id,
            secret_access_key=self.secret_access_key,
            now=self.clock.now(),
            content_type="application/json",
        )
        response = await http.request(
            self.client,
            "POST",
            SEND_PATH,
            content=raw_body,
            headers=headers,
            errors=ERRORS,
            raise_for_status=False,
        )
        if not (200 <= response.status_code < 300):
            err_type = _ses_error_type(response)
            rh = recipient_hash(to)
            log.warning(
                "ses_send_failed recipient_hash=%s status=%s error_type=%s",
                rh,
                response.status_code,
                err_type or "unknown",
            )
            if err_type in _TEMPORARY_ERROR_TYPES:
                raise EmailTemporary(
                    err_type.lower(),
                    f"SES temporary error {err_type} (HTTP {response.status_code})",
                    detail={"status": response.status_code, "error_type": err_type},
                )
            _raise_if_refused(response, err_type)
            http.check_status(response, ERRORS)
        data = http.json_body(response, ERRORS)
        message_id = data.get("MessageId") if isinstance(data, Mapping) else None
        if not isinstance(message_id, str) or not message_id:
            raise EmailIndeterminate("missing_message_id", "SES response contained no MessageId")
        log.info("ses_sent recipient_hash=%s message_id=%s", recipient_hash(to), message_id)
        return EmailResult(provider_id=message_id, accepted=True)

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        headers = sign_aws_v4(
            method="GET",
            host=self.host,
            path=ACCOUNT_PATH,
            body=b"",
            region=self.region,
            service=SERVICE,
            access_key_id=self.access_key_id,
            secret_access_key=self.secret_access_key,
            now=self.clock.now(),
        )
        try:
            response = await http.request(
                self.client, "GET", ACCOUNT_PATH, headers=headers, errors=ERRORS, raise_for_status=False
            )
            _raise_if_refused(response, _ses_error_type(response))
            http.check_status(response, ERRORS)
            payload = http.json_body(response, ERRORS)
        except EmailError as e:
            return HealthResult(False, self.name, f"{e.code}: {e}", int((time.monotonic() - started) * 1000))
        sending_enabled = bool(payload.get("SendingEnabled")) if isinstance(payload, Mapping) else False
        detail = "sending enabled" if sending_enabled else "SES sending disabled on account"
        return HealthResult(sending_enabled, self.name, detail, int((time.monotonic() - started) * 1000))
