from typing import TYPE_CHECKING

from rada.adapters.clock.port import Clock
from rada.adapters.errors import AdapterConfigError
from rada.adapters.registry import Registry
from rada.adapters.retry import RetryPolicy
from rada.adapters.sms.africastalking import AfricasTalkingSms
from rada.adapters.sms.decorators import HealthOnlySms, with_cost_reporting, with_retry
from rada.adapters.sms.fake import FakeSmsGateway
from rada.adapters.sms.meter import BudgetExceeded, CostMeter, MemoryCostMeter, MeterUnavailable, Purpose
from rada.adapters.sms.pg_meter import PgCostMeter
from rada.adapters.sms.port import (
    DeliveryReport,
    SmsError,
    SmsGateway,
    SmsIndeterminate,
    SmsPermanent,
    SmsResult,
    SmsTemporary,
)

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "AfricasTalkingSms",
    "BudgetExceeded",
    "CostMeter",
    "DeliveryReport",
    "FakeSmsGateway",
    "MemoryCostMeter",
    "MeterUnavailable",
    "PgCostMeter",
    "Purpose",
    "SmsError",
    "SmsGateway",
    "SmsIndeterminate",
    "SmsPermanent",
    "SmsResult",
    "SmsTemporary",
    "registry",
    "select",
    "with_cost_reporting",
    "with_retry",
]

registry: Registry[SmsGateway] = Registry("sms", "RADA_SMS_GATEWAY")


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else str(value)


def _fake(settings: "Settings") -> SmsGateway:
    return FakeSmsGateway(
        unit_cost_cents=settings.sms_unit_cost_cents,
        max_segments=settings.sms_max_segments,
        webhook_secret=_secret(settings.sms_webhook_secret),
    )


def _africastalking(settings: "Settings") -> SmsGateway:
    api_key = _secret(settings.at_api_key)
    if not settings.at_username or not api_key:
        raise AdapterConfigError(
            "missing_setting", "RADA_AT_USERNAME and RADA_AT_API_KEY are required when RADA_SMS_GATEWAY=africastalking"
        )
    return AfricasTalkingSms(
        username=settings.at_username,
        api_key=api_key,
        environment=settings.at_environment,
        sender_id=settings.sms_sender_id,
        webhook_secret=_secret(settings.sms_webhook_secret),
        max_segments=settings.sms_max_segments,
    )


registry.add("fake", _fake)
registry.add("africastalking", _africastalking)


def select(
    settings: "Settings",
    *,
    meter: CostMeter | None = None,
    purpose: Purpose | None = None,
    health_only: bool = False,
    clock: Clock | None = None,
    retry: RetryPolicy | None = None,
) -> SmsGateway:
    """Compose the gateway: `with_cost_reporting(with_retry(adapter))`.

    A gateway that can spend money (the adapter's `billable`, true unless it says otherwise) or any gateway in
    production sends only through a durable meter, whatever the environment is called: an unmetered gateway has
    no budget at all, and an in-memory one is reset by every restart. `health_only` (what `radactl adapters
    check` builds) needs no meter and gets a gateway that cannot send.
    """
    adapter = registry.build(settings.sms_gateway, settings)
    if health_only:
        return HealthOnlySms(with_retry(adapter, retry, clock))
    if settings.environment == "production" or getattr(adapter, "billable", True):
        if meter is None:
            raise AdapterConfigError(
                "meterless_gateway", "an SMS gateway that can spend money must be composed with a durable CostMeter"
            )
        if isinstance(meter, MemoryCostMeter):
            raise AdapterConfigError(
                "memory_meter",
                "MemoryCostMeter keeps the SMS budget in process memory, so a restart loop resets the spend to zero; "
                "a gateway that can spend money needs a durable CostMeter",
            )
    if meter is not None and purpose is None:
        raise AdapterConfigError("missing_purpose", "a metered gateway needs purpose 'otp', 'notice' or 'security'")
    gateway = with_retry(adapter, retry, clock)
    if meter is not None and purpose is not None:
        gateway = with_cost_reporting(gateway, meter, settings.sms_unit_cost_cents, purpose=purpose)
    return gateway
