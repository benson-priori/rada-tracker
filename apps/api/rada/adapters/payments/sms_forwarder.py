import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from rada.adapters.errors import HealthResult, RequestMeta
from rada.adapters.payments.port import (
    AckKind,
    PaymentMessage,
    PaymentPermanent,
    PaymentStatus,
    Registration,
    amount_to_cents,
    mask_msisdn,
    normalise_account_ref,
    normalise_name,
    normalise_shortcode,
    normalise_trans_id,
)
from rada.core.opday import NAIROBI

_RECEIPT = re.compile(r"^\s*([A-Z0-9]{10})\s+Confirmed\.", re.I)
_AMOUNT = re.compile(r"Ksh\s?([\d,]+(?:\.\d{1,2})?)", re.I)
_PAYER = re.compile(r"(?:received\s+from|from)\s+(.+?)\s+(254\d{9}|0[17]\d{8})", re.I)
_WHEN = re.compile(r"on\s+(\d{1,2}/\d{1,2}/\d{2,4})\s+at\s+(\d{1,2}:\d{2}\s*[AP]M)", re.I)
_ACCOUNT = re.compile(r"Account\s+Number\s+(.+?)(?=\s+(?:on\s+\d|New\s)|\.\s|\.$|$)", re.I)
_DATE_FORMATS = ("%d/%m/%y %I:%M %p", "%d/%m/%Y %I:%M %p")


class SmsForwarderPaymentSource:
    name = "sms_forwarder"

    def __init__(self, max_amount_cents: int | None = 50_000_000):
        self.max_amount_cents = max_amount_cents

    async def register(self, shortcode: str, confirmation_url: str, validation_url: str) -> Registration:
        raise PaymentPermanent("not_supported", "the SMS forwarder source has no registration step")

    def verify_origin(self, meta: RequestMeta) -> bool:
        return False

    def parse(self, raw: Mapping[str, Any]) -> PaymentMessage:
        text = " ".join(str(raw.get("text") or "").split())
        shortcode = normalise_shortcode(raw.get("shortcode"))
        receipt = _RECEIPT.match(text)
        amount = _AMOUNT.search(text)
        payer = _PAYER.search(text)
        when = _WHEN.search(text)
        if not (receipt and amount and payer and when):
            raise PaymentPermanent("unparseable_sms", "text is not a recognised M-Pesa confirmation")
        trans_time = _parse_when(when.group(1), when.group(2))
        account = _ACCOUNT.search(text)
        kind = "paybill" if account else "till"
        return PaymentMessage(
            trans_id=normalise_trans_id(receipt.group(1)),
            amount_cents=amount_to_cents(amount.group(1).replace(",", ""), self.max_amount_cents),
            trans_time_utc=trans_time,
            shortcode=shortcode,
            account_ref=normalise_account_ref(account.group(1).rstrip(".") if account else ""),
            msisdn_masked=mask_msisdn(_e164_digits(payer.group(2))),
            payer_name=normalise_name(payer.group(1)),
            raw=dict(raw),
            kind=kind,
        )

    def ack_payload(self, kind: AckKind, accept: bool = True, reason: str | None = None) -> dict[str, Any]:
        return {"result": "accepted" if accept else "rejected", "reason": reason}

    async def status(self, trans_id: str, shortcode: str) -> PaymentStatus:
        return PaymentStatus(normalise_trans_id(trans_id), "unknown")

    def parse_status_result(self, raw: Mapping[str, Any]) -> PaymentStatus:
        raise PaymentPermanent("not_supported", "the SMS forwarder source has no status callback")

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name, "pure parser, no transport yet", 0)


def _parse_when(date_text: str, time_text: str) -> datetime:
    text = f"{date_text} {time_text.upper().replace(' ', '')}"
    text = re.sub(r"(\d)(AM|PM)$", r"\1 \2", text)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=NAIROBI).astimezone(UTC)
        except ValueError:
            continue
    raise PaymentPermanent("invalid_trans_time", "could not read the date and time from the SMS")


def _e164_digits(number: str) -> str:
    return "254" + number[1:] if number.startswith("0") else number
