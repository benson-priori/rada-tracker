from typing import TYPE_CHECKING

from rada.adapters.push.fake import FakePushGateway
from rada.adapters.push.none import NullPushGateway
from rada.adapters.push.port import (
    PushError,
    PushGateway,
    PushIndeterminate,
    PushPermanent,
    PushResult,
    PushTemporary,
)
from rada.adapters.registry import Registry

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "FakePushGateway",
    "NullPushGateway",
    "PushError",
    "PushGateway",
    "PushIndeterminate",
    "PushPermanent",
    "PushResult",
    "PushTemporary",
    "registry",
    "select",
]

registry: Registry[PushGateway] = Registry("push", "RADA_PUSH_GATEWAY")
registry.add("none", lambda settings: NullPushGateway())
registry.add("fake", lambda settings: FakePushGateway())


def select(settings: "Settings") -> PushGateway:
    return registry.build(settings.push_gateway, settings)
