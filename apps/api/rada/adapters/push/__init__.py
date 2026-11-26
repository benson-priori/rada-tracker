from typing import TYPE_CHECKING

from rada.adapters.push.expo import ExpoPush
from rada.adapters.push.fake import FakePushGateway
from rada.adapters.push.none import NullPushGateway
from rada.adapters.push.port import (
    PushError,
    PushGateway,
    PushIndeterminate,
    PushPermanent,
    PushReceipt,
    PushReceipts,
    PushResult,
    PushTemporary,
)
from rada.adapters.registry import Registry

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "ExpoPush",
    "FakePushGateway",
    "NullPushGateway",
    "PushError",
    "PushGateway",
    "PushIndeterminate",
    "PushPermanent",
    "PushReceipt",
    "PushReceipts",
    "PushResult",
    "PushTemporary",
    "registry",
    "select",
]

registry: Registry[PushGateway] = Registry("push", "RADA_PUSH_GATEWAY")
registry.add("none", lambda settings: NullPushGateway())
registry.add("fake", lambda settings: FakePushGateway())


def _secret(value: object) -> str | None:
    if value is None:
        return None
    getter = getattr(value, "get_secret_value", None)
    return str(getter()) if getter else str(value)


registry.add("expo", lambda settings: ExpoPush(access_token=_secret(settings.expo_access_token)))


def select(settings: "Settings") -> PushGateway:
    return registry.build(settings.push_gateway, settings)
