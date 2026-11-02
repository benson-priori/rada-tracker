from typing import TYPE_CHECKING

from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock
from rada.adapters.errors import AdapterConfigError
from rada.adapters.payments.daraja import DarajaPaymentSource
from rada.adapters.payments.decorators import RetryingStatementSource, with_retry
from rada.adapters.payments.fake import FakePaymentSource
from rada.adapters.payments.none import NoPaymentSource
from rada.adapters.payments.port import (
    PaymentError,
    PaymentIndeterminate,
    PaymentMessage,
    PaymentPermanent,
    PaymentSource,
    PaymentStatus,
    PaymentTemporary,
    Registration,
    StatementLine,
    StatementPage,
    StatementSource,
    decode_json,
)
from rada.adapters.payments.sms_forwarder import SmsForwarderPaymentSource
from rada.adapters.registry import Registry
from rada.adapters.retry import RetryPolicy

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "DarajaPaymentSource",
    "FakePaymentSource",
    "NoPaymentSource",
    "PaymentError",
    "PaymentIndeterminate",
    "PaymentMessage",
    "PaymentPermanent",
    "PaymentSource",
    "PaymentStatus",
    "PaymentTemporary",
    "Registration",
    "SmsForwarderPaymentSource",
    "StatementLine",
    "StatementPage",
    "StatementSource",
    "decode_json",
    "registry",
    "select",
    "select_one",
    "select_statement_source",
    "with_retry",
]

registry: Registry[PaymentSource] = Registry("payments", "RADA_PAYMENT_SOURCES")
statements: Registry[StatementSource] = Registry("statement", "RADA_PAYMENT_SOURCES")


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else str(value)


def _fake(settings: "Settings") -> FakePaymentSource:
    if settings.environment == "production":
        raise AdapterConfigError(
            "fake_payment_source_in_production",
            "the fake payment source accepts a payment callback from any process on this host; production must set "
            "RADA_PAYMENT_SOURCES=daraja, or none while payments are off",
        )
    return FakePaymentSource(max_amount_cents=settings.payments_max_amount_cents)


def _daraja(settings: "Settings") -> DarajaPaymentSource:
    key, secret = _secret(settings.daraja_consumer_key), _secret(settings.daraja_consumer_secret)
    if not key or not secret:
        raise AdapterConfigError(
            "missing_setting",
            "RADA_DARAJA_CONSUMER_KEY and RADA_DARAJA_CONSUMER_SECRET are required "
            "when RADA_PAYMENT_SOURCES includes daraja",
        )
    allow = (
        [p.strip() for p in settings.daraja_ip_allowlist.split(",") if p.strip()]
        if settings.daraja_ip_allowlist
        else None
    )
    return DarajaPaymentSource(
        key,
        secret,
        settings.daraja_environment,
        ip_allowlist=allow,
        initiator_name=settings.daraja_initiator_name,
        security_credential=_secret(settings.daraja_security_credential),
        webhook_key=_secret(settings.daraja_webhook_key),
        callback_base_url=settings.daraja_callback_base_url,
        max_amount_cents=settings.payments_max_amount_cents,
    )


def _sms_forwarder(settings: "Settings") -> PaymentSource:
    return SmsForwarderPaymentSource(max_amount_cents=settings.payments_max_amount_cents)


registry.add("fake", _fake)
registry.add("daraja", _daraja)
registry.add("sms_forwarder", _sms_forwarder)
registry.add("none", lambda settings: NoPaymentSource())
statements.add("fake", _fake)
statements.add("daraja", _daraja)
statements.add("none", lambda settings: NoPaymentSource())


def select_one(
    settings: "Settings", name: str, *, clock: Clock | None = None, retry: RetryPolicy | None = None
) -> PaymentSource:
    return with_retry(registry.build(name, settings), retry, clock)


def select(
    settings: "Settings", *, clock: Clock | None = None, retry: RetryPolicy | None = None
) -> dict[str, PaymentSource]:
    names = list(dict.fromkeys(settings.payment_sources))
    if not names:
        raise AdapterConfigError(
            "missing_setting", f"RADA_PAYMENT_SOURCES must name at least one of: {', '.join(registry.names())}"
        )
    if "none" in names and len(names) > 1:
        raise AdapterConfigError(
            "payments_off_with_a_source", "RADA_PAYMENT_SOURCES=none switches payments off, so it names no other source"
        )
    return {name: select_one(settings, name, clock=clock, retry=retry) for name in names}


def select_statement_source(
    settings: "Settings", *, clock: Clock | None = None, retry: RetryPolicy | None = None
) -> StatementSource:
    """The source a paybill's statement is pulled from: Daraja when `RADA_PAYMENT_SOURCES` names it, otherwise the
    fake, otherwise `none`, whose statement is always empty. No other source has a statement, so naming none of them
    is refused at start-up."""
    selected = set(settings.payment_sources)
    name = next((n for n in ("daraja", "fake", "none") if n in selected), None)
    if name is None:
        raise AdapterConfigError(
            "missing_setting", "pulling a statement needs daraja, fake or none in RADA_PAYMENT_SOURCES"
        )
    return RetryingStatementSource(statements.build(name, settings), retry or RetryPolicy(), clock or SystemClock())
