from collections.abc import Iterable
from typing import Literal

from rada.adapters.breach.port import (
    BreachCheckIndeterminate,
    BreachCheckPermanent,
    BreachCheckTemporary,
    validate_password,
)
from rada.adapters.errors import HealthResult

DEFAULT_KNOWN = ("password", "123456", "12345678", "qwerty", "Password1!", "letmein", "rada2026")
FailureKind = Literal["temporary", "permanent", "indeterminate"]
_FAILURES = {
    "temporary": BreachCheckTemporary,
    "permanent": BreachCheckPermanent,
    "indeterminate": BreachCheckIndeterminate,
}


class FakeBreachedPasswordChecker:
    name = "fake"

    def __init__(self, known: Iterable[str] = DEFAULT_KNOWN):
        self.known = set(known)
        self.checks = 0
        self.healthy = True
        self._failures: list[FailureKind] = []

    def add(self, password: str) -> None:
        self.known.add(password)

    def fail_next(self, kind: FailureKind, times: int = 1) -> None:
        self._failures.extend([kind] * times)

    async def is_breached(self, password: str) -> bool:
        validate_password(password)
        if self._failures:
            kind = self._failures.pop(0)
            raise _FAILURES[kind](f"fake_{kind}", f"fake {kind} failure")
        self.checks += 1
        return password in self.known

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, self.name, "" if self.healthy else "forced unhealthy", 0)
