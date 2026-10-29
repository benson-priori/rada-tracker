from typing import TYPE_CHECKING

from rada.adapters.clock.fake import FakeClock
from rada.adapters.clock.port import Clock
from rada.adapters.clock.system import SystemClock

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = ["Clock", "FakeClock", "SystemClock", "select"]


def select(settings: "Settings | None" = None) -> Clock:
    return SystemClock()
