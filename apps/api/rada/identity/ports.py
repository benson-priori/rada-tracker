from datetime import datetime
from typing import Any, Protocol


class SmsSender(Protocol):
    async def send(self, to_e164: str, body: str, idempotency_key: str) -> Any: ...


class EmailSender(Protocol):
    async def send(self, to_email: str, subject: str, body_text: str, body_html: str, idempotency_key: str) -> Any: ...


class TotpVerifier(Protocol):
    def verify(self, secret: bytes, code: str, at: datetime) -> int | None: ...


class BreachedPasswordChecker(Protocol):
    async def is_breached(self, password: str) -> bool: ...


class Clock(Protocol):
    def now(self) -> datetime: ...
