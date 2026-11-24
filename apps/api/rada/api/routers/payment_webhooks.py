"""Safaricom's callbacks for Daraja, mounted only when `RADA_PAYMENT_SOURCES` names daraja: a tenant shortcode's C2B
confirmation and validation, the same for Rada's own billing paybill, the transaction-status result and timeout, and
the Pull callback (`docs/integrations/daraja.md`). Each door has its own path secret, which `webhook_guard` compares
before the source judges the origin; both refusals answer 404, and a door whose secret is not set answers 404 to
everyone. Only the `webhook` rate class applies. A confirmation is stored before it is judged, so a judgement that
fails still acks and the worker's sweeper judges the row later; telling a repeat from a payment is
`payments.job_process_inbox`'s."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.params import Depends as Dependency

from rada.adapters.clock.port import Clock
from rada.adapters.payments import PaymentPermanent, PaymentSource, decode_json
from rada.adapters.payments.daraja import (
    CALLBACK_PATHS,
    billing_path_secret,
    c2b_path_secret,
    pull_path_secret,
    status_path_secret,
)
from rada.adapters.payments.port import normalise_shortcode
from rada.api.security.deps import client_ip, rate_limited, runtime
from rada.api.security.webhooks import webhook_guard
from rada.core.errors import error_code
from rada.core.settings import Settings
from rada.payments.inbox import PaymentsInbox, kept_headers
from rada.payments.intake import PaymentIntake, Stored
from rada.payments.models import InboxSource

log = logging.getLogger("rada.api.payment_webhooks")

Ack = dict[str, Any]


@dataclass(frozen=True, slots=True, repr=False)
class WebhookSecrets:
    """Each door's path secret, derived from `RADA_DARAJA_WEBHOOK_KEY`. Empty means the door answers 404. Never log
    one."""

    key: str

    @classmethod
    def from_settings(cls, s: Settings) -> "WebhookSecrets":
        return cls(s.daraja_webhook_key.get_secret_value() if s.daraja_webhook_key else "")

    def c2b(self, shortcode: str) -> str:
        return _per_shortcode(c2b_path_secret, self.key, shortcode)

    def billing(self, shortcode: str) -> str:
        return _per_shortcode(billing_path_secret, self.key, shortcode)

    def status_result(self, _: str) -> str:
        return status_path_secret(self.key, "result")

    def status_timeout(self, _: str) -> str:
        return status_path_secret(self.key, "timeout")

    def pull(self, _: str) -> str:
        return pull_path_secret(self.key)


def _per_shortcode(derive: Callable[[str, str], str], key: str, shortcode: str) -> str:
    try:
        return derive(key, normalise_shortcode(shortcode))
    except PaymentPermanent:
        return ""


def router(
    source: PaymentSource, inbox: PaymentsInbox, intake: PaymentIntake, secrets: WebhookSecrets, clock: Clock
) -> APIRouter:
    r = APIRouter(include_in_schema=False, dependencies=[Depends(rate_limited("webhook"))])

    def guarded(name: str, secret_for: Callable[[str], str], key_param: str | None = None) -> list[Dependency]:
        return [Depends(webhook_guard(name, secret_for, source.verify_origin, key_param=key_param))]

    async def store(request: Request, kind: InboxSource, shortcode: str) -> None:
        raw = await request.body()
        headers = kept_headers(request.headers)
        peer = client_ip(request, runtime(request).settings)
        inbox_id = await inbox.append(kind, raw, headers, peer, normalise_shortcode(shortcode))
        try:
            row = Stored(inbox_id, kind, raw, headers, peer, clock.now())
            await intake.judge(row)
        except Exception as e:
            log.warning("payments.webhook_judge_failed", extra={"inbox_id": inbox_id, "error": error_code(e)})

    @r.post(CALLBACK_PATHS["c2b"], dependencies=guarded("daraja_c2b", secrets.c2b, "shortcode"))
    async def c2b_confirmation(request: Request, shortcode: str) -> Ack:
        await store(request, "daraja_c2b", shortcode)
        return source.ack_payload("confirmation")

    @r.post(CALLBACK_PATHS["c2b_validate"], dependencies=guarded("daraja_c2b", secrets.c2b, "shortcode"))
    async def c2b_validation() -> Ack:
        return source.ack_payload("validation")

    @r.post(CALLBACK_PATHS["billing"], dependencies=guarded("daraja_billing", secrets.billing, "shortcode"))
    async def billing_confirmation(request: Request, shortcode: str) -> Ack:
        await store(request, "daraja_billing", shortcode)
        return source.ack_payload("confirmation")

    @r.post(CALLBACK_PATHS["billing_validate"], dependencies=guarded("daraja_billing", secrets.billing, "shortcode"))
    async def billing_validation() -> Ack:
        return source.ack_payload("validation")

    @r.post(CALLBACK_PATHS["status_result"], dependencies=guarded("daraja_status_result", secrets.status_result))
    async def status_result(request: Request) -> Ack:
        try:
            raw = decode_json(await request.body())
            status = source.parse_status_result(raw)
        except PaymentPermanent as e:
            log.warning("payments.status_result_unparseable", extra={"error": e.code})
            return source.ack_payload("confirmation")
        if status.query_ref:
            await inbox.status_result(status.trans_id, status.query_ref, raw)
        else:
            log.warning("payments.status_result_unparseable", extra={"error": "no_conversation_id"})
        return source.ack_payload("confirmation")

    @r.post(CALLBACK_PATHS["status_timeout"], dependencies=guarded("daraja_status_timeout", secrets.status_timeout))
    async def status_timeout(request: Request) -> Ack:
        log.info("payments.status_timeout", extra={"bytes": len(await request.body())})
        return source.ack_payload("confirmation")

    @r.post(CALLBACK_PATHS["pull"], dependencies=guarded("daraja_pull", secrets.pull))
    async def pull_callback(request: Request) -> Ack:
        log.info("payments.pull_callback", extra={"bytes": len(await request.body())})
        return source.ack_payload("confirmation")

    return r
