from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import HealthResult, RequestMeta
from rada.adapters.payments.port import (
    AckKind,
    PaymentIndeterminate,
    PaymentMessage,
    PaymentPermanent,
    PaymentStatus,
    PaymentTemporary,
    Registration,
    StatementLine,
    StatementPage,
    StatusState,
    amount_to_cents,
    check_pull_window,
    ip_allowed,
    mask_msisdn,
    normalise_account_ref,
    normalise_name,
    normalise_shortcode,
    normalise_state,
    normalise_trans_id,
    parse_allowlist,
    validate_callback_url,
)

FailureKind = Literal["temporary", "permanent", "indeterminate"]
_FAILURES = {"temporary": PaymentTemporary, "permanent": PaymentPermanent, "indeterminate": PaymentIndeterminate}
KINDS = {"paybill": "paybill", "till": "till"}


class FakePaymentSource:
    name = "fake"

    def __init__(
        self,
        allow_ips: Iterable[str] = ("127.0.0.1", "::1"),
        clock: Clock | None = None,
        max_amount_cents: int | None = 50_000_000,
    ):
        self.allowlist = parse_allowlist(None, allow_ips)
        self.clock = clock or SystemClock()
        self.max_amount_cents = max_amount_cents
        self.registrations: list[Registration] = []
        self.parsed: dict[str, int] = {}
        self.states: dict[str, StatusState] = {}
        self.origin_rejected = 0
        self.healthy = True
        self.statement: dict[str, list[StatementLine]] = {}
        self.page_size = 1000
        self._failures: list[FailureKind] = []
        self._seq = 0

    def fail_next(self, kind: FailureKind, times: int = 1) -> None:
        self._failures.extend([kind] * times)

    def _maybe_fail(self, what: str) -> None:
        if self._failures:
            kind = self._failures.pop(0)
            raise _FAILURES[kind](f"fake_{kind}", f"fake {kind} failure during {what}")

    def generate(
        self,
        shortcode: str,
        amount_cents: int,
        *,
        account_ref: str = "",
        msisdn: str = "254711000000",
        payer_name: str = "TEST PAYER",
        at: datetime | None = None,
        kind: str = "paybill",
        trans_id: str | None = None,
        on_statement: bool = True,
    ) -> dict[str, Any]:
        """A confirmation body for money paid to `shortcode`. Unless `on_statement` is false, the payment also shows
        on the shortcode's statement, as real money does; a body with no statement line stands for a forgery."""
        self._seq += 1
        when = at or self.clock.now()
        trans_id = trans_id or f"FAKE{self._seq:06d}"
        if on_statement:
            self.post_to_statement(shortcode, trans_id, amount_cents, when, account_ref)
        return {
            "trans_id": trans_id,
            "amount": f"{amount_cents // 100}.{amount_cents % 100:02d}",
            "trans_time": when.astimezone(UTC).isoformat(),
            "shortcode": shortcode,
            "account_ref": account_ref,
            "msisdn": msisdn,
            "payer_name": payer_name,
            "kind": kind,
        }

    async def register(self, shortcode: str, confirmation_url: str, validation_url: str) -> Registration:
        shortcode = normalise_shortcode(shortcode)
        validate_callback_url(confirmation_url)
        validate_callback_url(validation_url)
        self._maybe_fail("register")
        self._seq += 1
        registration = Registration(shortcode, confirmation_url, validation_url, f"fake-reg-{self._seq:04d}", True)
        self.registrations.append(registration)
        return registration

    def verify_origin(self, meta: RequestMeta) -> bool:
        ok = ip_allowed(meta.client_ip, self.allowlist)
        if not ok:
            self.origin_rejected += 1
        return ok

    def parse(self, raw: Mapping[str, Any]) -> PaymentMessage:
        trans_id = normalise_trans_id(raw.get("trans_id"))
        when = raw.get("trans_time")
        try:
            at = datetime.fromisoformat(str(when))
        except (TypeError, ValueError) as e:
            raise PaymentPermanent("invalid_trans_time", "trans_time must be ISO 8601") from e
        if at.tzinfo is None:
            raise PaymentPermanent("invalid_trans_time", "trans_time must carry a timezone")
        message = PaymentMessage(
            trans_id=trans_id,
            amount_cents=amount_to_cents(raw.get("amount"), self.max_amount_cents),
            trans_time_utc=at.astimezone(UTC),
            shortcode=normalise_shortcode(raw.get("shortcode")),
            account_ref=normalise_account_ref(raw.get("account_ref")),
            msisdn_masked=mask_msisdn(raw.get("msisdn")),
            payer_name=normalise_name(raw.get("payer_name")),
            raw=dict(raw),
            kind=KINDS.get(str(raw.get("kind", "")), "unknown"),  # type: ignore[arg-type]
        )
        self.parsed[trans_id] = self.parsed.get(trans_id, 0) + 1
        self.states.setdefault(trans_id, "completed")
        return message

    def ack_payload(self, kind: AckKind, accept: bool = True, reason: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {"kind": kind, "result": "accepted" if accept else "rejected"}
        if reason and not accept:
            payload["reason"] = reason
        return payload

    def reverse(self, trans_id: str) -> None:
        self.states[normalise_trans_id(trans_id)] = "reversed"

    async def status(self, trans_id: str, shortcode: str) -> PaymentStatus:
        trans_id = normalise_trans_id(trans_id)
        normalise_shortcode(shortcode)
        self._maybe_fail("status")
        return PaymentStatus(trans_id, self.states.get(trans_id, "unknown"), query_ref=f"fake-q-{trans_id}")

    def parse_status_result(self, raw: Mapping[str, Any]) -> PaymentStatus:
        trans_id = normalise_trans_id(raw.get("trans_id"))
        amount = raw.get("amount")
        return PaymentStatus(
            trans_id,
            normalise_state(raw.get("state")),
            amount_to_cents(amount, self.max_amount_cents) if amount is not None else None,
            str(raw.get("query_ref") or "") or None,
            dict(raw),
        )

    def post_to_statement(
        self,
        shortcode: str,
        trans_id: str,
        amount_cents: int,
        at: datetime,
        bill_ref: str = "",
        kind: str = "c2b-pay-bill-debit",
    ) -> StatementLine:
        line = StatementLine(
            normalise_trans_id(trans_id), amount_cents, at.astimezone(UTC), normalise_account_ref(bill_ref), kind
        )
        self.statement.setdefault(normalise_shortcode(shortcode), []).append(line)
        return line

    async def pull(self, shortcode: str, start: datetime, end: datetime, offset: int = 0) -> StatementPage:
        shortcode = normalise_shortcode(shortcode)
        check_pull_window(start, end, offset)
        self._maybe_fail("pull")
        lines = [line for line in self.statement.get(shortcode, []) if start <= line.trx_at <= end]
        page = tuple(lines[offset : offset + self.page_size])
        return StatementPage(page, offset + len(page) if page else None)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, self.name, "" if self.healthy else "forced unhealthy", 0)
