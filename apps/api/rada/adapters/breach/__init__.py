from typing import TYPE_CHECKING

from rada.adapters.breach.fake import FakeBreachedPasswordChecker
from rada.adapters.breach.hibp import HibpBreachedPasswordChecker
from rada.adapters.breach.port import (
    BreachCheckError,
    BreachCheckIndeterminate,
    BreachCheckPermanent,
    BreachCheckTemporary,
    BreachedPasswordChecker,
)
from rada.adapters.errors import AdapterConfigError
from rada.adapters.registry import Registry

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "BreachCheckError",
    "BreachCheckIndeterminate",
    "BreachCheckPermanent",
    "BreachCheckTemporary",
    "BreachedPasswordChecker",
    "FakeBreachedPasswordChecker",
    "HibpBreachedPasswordChecker",
    "registry",
    "select",
]

registry: Registry[BreachedPasswordChecker] = Registry("breach", "RADA_BREACHED_PASSWORD_CHECKER")
registry.add("fake", lambda settings: FakeBreachedPasswordChecker())
registry.add("hibp", lambda settings: HibpBreachedPasswordChecker())


def select(settings: "Settings") -> BreachedPasswordChecker:
    if settings.environment == "production" and settings.breached_password_checker == "fake":
        raise AdapterConfigError(
            "fake_breach_checker_in_production",
            "the fake breached-password checker knows a handful of passwords and would accept every other "
            "known-breached one; production must set RADA_BREACHED_PASSWORD_CHECKER=hibp",
        )
    return registry.build(settings.breached_password_checker, settings)
