"""In-memory fake email gateway for tests and local development."""

import secrets
from dataclasses import dataclass
from typing import Literal

from rada.adapters.email.port import (
    EmailIndeterminate,
    EmailPermanent,
    EmailResult,
    EmailServiceRefused,
    EmailTemporary,
    validate_body,
    validate_email,
    validate_idempotency_key,
    validate_subject,
)
from rada.adapters.errors import HealthResult

FailureKind = Literal["temporary", "permanent", "refused", "indeterminate"]
_FAILURES = {
    "temporary": EmailTemporary,
    "permanent": EmailPermanent,
    "refused": EmailServiceRefused,
    "indeterminate": EmailIndeterminate,
}
_DEFAULT_CODES = {
    "temporary": "provider_unavailable",
    "permanent": "rejected",
    "refused": "http_403",
    "indeterminate": "response_lost",
}


@dataclass(frozen=True)
class FakeEmailSend:
    to: str
    subject: str
    body_text: str
    body_html: str
    idempotency_key: str
    result: EmailResult


class FakeEmailGateway:
    name = "fake"

    def __init__(self) -> None:
        self.sent: list[FakeEmailSend] = []
        self.healthy = True
        self.closed = False
        self._by_key: dict[str, FakeEmailSend] = {}
        self._failures: list[tuple[FailureKind, str]] = []
        self._run = secrets.token_hex(4)
        self._seq = 0

    def fail_next(self, kind: FailureKind, times: int = 1, code: str | None = None) -> None:
        self._failures.extend([(kind, code or _DEFAULT_CODES[kind])] * times)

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
        key = validate_idempotency_key(idempotency_key)
        prior = self._by_key.get(key)
        if prior is not None:
            if (prior.to, prior.subject, prior.body_text) != (to, subj, text):
                raise EmailPermanent("idempotency_key_reused", "idempotency key was used for a different email")
            return prior.result
        if self._failures:
            kind, code = self._failures.pop(0)
            if kind == "indeterminate":
                self._record(to, subj, text, html_body, key)
            raise _FAILURES[kind](code, f"fake {kind} failure")
        record = self._record(to, subj, text, html_body, key)
        self._by_key[key] = record
        return record.result

    def _record(self, to: str, subj: str, text: str, html_body: str, key: str) -> FakeEmailSend:
        self._seq += 1
        provider_id = f"fake-email-{self._run}-{self._seq:06d}"
        record = FakeEmailSend(to, subj, text, html_body, key, EmailResult(provider_id, True))
        self.sent.append(record)
        return record

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, self.name, "" if self.healthy else "forced unhealthy", 0)

    async def aclose(self) -> None:
        self.closed = True
