from collections.abc import Mapping
from datetime import datetime
from typing import Any

from rada.adapters.errors import HealthResult, RequestMeta
from rada.adapters.payments.port import (
    AckKind,
    PaymentMessage,
    PaymentPermanent,
    PaymentStatus,
    Registration,
    StatementPage,
    check_pull_window,
    normalise_shortcode,
)


def _off(what: str) -> PaymentPermanent:
    return PaymentPermanent("payments_off", f"payments are off (RADA_PAYMENT_SOURCES=none), so there is no {what}")


class NoPaymentSource:
    """Payments switched off. No caller passes as a provider, a statement is always empty, and nothing is registered
    or queried, so a process that needs a source and a statement runs without trusting anyone's money."""

    name = "none"

    def __init__(self) -> None:
        self.origin_rejected = 0

    async def register(self, shortcode: str, confirmation_url: str, validation_url: str) -> Registration:
        raise _off("registration")

    def verify_origin(self, meta: RequestMeta) -> bool:
        self.origin_rejected += 1
        return False

    def parse(self, raw: Mapping[str, Any]) -> PaymentMessage:
        raise _off("confirmation to read")

    def ack_payload(self, kind: AckKind, accept: bool = True, reason: str | None = None) -> dict[str, Any]:
        return {"kind": kind, "result": "rejected", "reason": "payments_off"}

    async def status(self, trans_id: str, shortcode: str) -> PaymentStatus:
        raise _off("status query")

    def parse_status_result(self, raw: Mapping[str, Any]) -> PaymentStatus:
        raise _off("status result to read")

    async def pull(self, shortcode: str, start: datetime, end: datetime, offset: int = 0) -> StatementPage:
        normalise_shortcode(shortcode)
        check_pull_window(start, end, offset)
        return StatementPage((), None)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name, "payments off", 0)
