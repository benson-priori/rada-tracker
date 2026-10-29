"""Delivery reports: what the provider says became of a message, judged by the gateway and kept by
`alerts.delivery_report_record`. The API's webhook runs it. A report never changes a notification.

Nothing logged carries the payload (Africa's Talking sends the phone number) or the path secret.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from rada.adapters.errors import RequestMeta
from rada.adapters.sms.port import PROVIDER_NAME_RULE, SmsGateway, SmsPermanent, provider_name_ok
from rada.core.db import Db
from rada.core.errors import Invalid, NotFound

log = logging.getLogger("rada.alerts.delivery")

BAD_REPORT = "bad_report"


@dataclass(frozen=True, slots=True)
class Receipt:
    """`verdict` is the database's `recorded`, `repeat` or `ignored`, or `bad_report` for a report that can never be
    kept (`code` says why). Every receipt is answered with an empty 2xx: the provider retries anything else, and a
    retry carries the same body. `notification_id` is for the log, never for the response."""

    verdict: str
    notification_id: int | None = None
    code: str | None = None


class DeliveryReports:
    """The `rada_api` side of delivery reports. `gateway` is the composed gateway the API already holds, so its `name`
    is the provider the sender marked the notification with."""

    def __init__(self, db: Db, gateway: SmsGateway):
        if not provider_name_ok(gateway.name):
            raise ValueError(PROVIDER_NAME_RULE)
        self.db = db
        self.gateway = gateway

    async def receive(self, meta: RequestMeta, payload: Mapping[str, Any]) -> Receipt:
        """Raises `NotFound` when the origin is not the provider (the guard's uniform 404, nothing kept), and a
        database error as it comes, so the API answers 5xx and the provider retries. The guard checks the origin
        first; checking it again here keeps a route mounted without the guard from storing a forged report."""
        if not self.gateway.verify_origin(meta):
            log.warning(
                "delivery report from an unverified origin",
                extra={"event": "alerts.delivery_origin_rejected", "provider": self.gateway.name},
            )
            raise NotFound()
        try:
            report = self.gateway.parse_delivery_report(payload)
        except SmsPermanent as e:
            return self._refused(e.code)
        try:
            row = await self.db.call_one(
                "alerts.delivery_report_record",
                self.gateway.name,
                report.provider_id,
                report.state,
                report.failure_reason,
            )
        except Invalid as e:
            return self._refused(e.code)
        receipt = Receipt(str(row["result"]), row["notification_id"])
        log.info(
            "delivery report kept",
            extra={
                "event": "alerts.delivery_report",
                "provider": self.gateway.name,
                "provider_ref": report.provider_id,
                "state": report.state,
                "failure_reason": report.failure_reason,
                "verdict": receipt.verdict,
                "notification_id": receipt.notification_id,
            },
        )
        return receipt

    def _refused(self, code: str) -> Receipt:
        log.warning(
            "delivery report answered and not kept",
            extra={"event": "alerts.delivery_report_refused", "provider": self.gateway.name, "code": code},
        )
        return Receipt(BAD_REPORT, code=code)
