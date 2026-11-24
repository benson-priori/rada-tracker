import json
from collections.abc import Mapping
from datetime import UTC
from typing import Any

from rada.adapters.payments import PaymentMessage
from rada.core.db import Db
from rada.core.records import jsonb
from rada.payments.models import InboxSource

EVIDENCE_HEADERS = frozenset(
    {"content-type", "content-length", "user-agent", "x-forwarded-for", "x-real-ip", "x-request-id", "date"}
)
HEADER_VALUE_MAX = 512
ERROR_MAX = 200


def kept_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
    """The headers worth keeping as evidence of where a body came from. An allowlist, so a credential header nobody
    has named yet never reaches the inbox; values are cut so the set stays far below `inbox_append`'s 8 KiB, which
    would otherwise refuse the body itself."""
    return {k.lower(): str(v)[:HEADER_VALUE_MAX] for k, v in (headers or {}).items() if k.lower() in EVIDENCE_HEADERS}


class PaymentsInbox:
    """The webhook half of the money path: store every body before judging it, then record the verdict."""

    def __init__(self, db: Db):
        self.db = db

    async def append(
        self,
        source: InboxSource,
        raw: bytes,
        headers: Mapping[str, str] | None = None,
        peer: str | None = None,
        door_shortcode: str | None = None,
    ) -> int:
        """`peer` is the address `webhook_guard` judged, `client_ip(request, settings)`, never the socket peer: behind
        Caddy that is 127.0.0.1, and `PaymentIntake.judge` checks the origin on the stored value again, so every real
        confirmation would be marked `mismatch`. `door_shortcode` is the shortcode in the Daraja path the body came in
        on; the row keeps it, so whoever judges the body, a body paid to another shortcode is a mismatch."""
        return int(
            await self.db.call_value(
                "payments.inbox_append", source, raw, jsonb(kept_headers(headers)), peer, door_shortcode
            )
        )

    async def mark_parsed(self, inbox_id: int, message: PaymentMessage) -> str:
        """The database's verdict: `parsed`, or `mismatch` when the row's door names another shortcode."""
        parsed = {
            "amount_cents": message.amount_cents,
            "trans_time": message.trans_time_utc.astimezone(UTC),
            "shortcode": message.shortcode,
            "account_ref": message.account_ref or None,
            "payer_masked": message.msisdn_masked or None,
        }
        return str(await self.db.call_value("payments.inbox_mark_parsed", inbox_id, message.trans_id, jsonb(parsed)))

    async def mark_unparseable(self, inbox_id: int, error: str) -> None:
        await self.db.call_value("payments.inbox_mark_unparseable", inbox_id, error[:ERROR_MAX])

    async def mark_mismatch(self, inbox_id: int, error: str) -> None:
        await self.db.call_value("payments.inbox_mark_mismatch", inbox_id, error[:ERROR_MAX])

    async def status_result(self, trans_id: str, conversation_id: str, raw: Mapping[str, Any]) -> int:
        body = json.dumps(dict(raw), separators=(",", ":"), allow_nan=False)
        return int(await self.db.call_value("payments.status_result_append", trans_id, conversation_id, body))
