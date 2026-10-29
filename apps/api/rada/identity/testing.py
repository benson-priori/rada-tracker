from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class FakeSmsResult:
    provider_id: str
    accepted: bool = True
    cost_cents: int | None = 100
    segments: int = 1


class FakeSms:
    def __init__(self, fail: Exception | None = None):
        self.sent: list[dict] = []
        self.keys: set[str] = set()
        self.fail = fail

    async def send(self, to_e164: str, body: str, idempotency_key: str) -> FakeSmsResult:
        if self.fail is not None:
            raise self.fail
        if idempotency_key in self.keys:
            return FakeSmsResult(provider_id=f"dup-{len(self.sent)}")
        self.keys.add(idempotency_key)
        self.sent.append({"to": to_e164, "body": body, "key": idempotency_key})
        return FakeSmsResult(provider_id=f"fake-{len(self.sent)}")


@dataclass
class FakeClock:
    current: datetime = field(default_factory=lambda: datetime(2026, 10, 16, 9, 0, tzinfo=UTC))

    def now(self) -> datetime:
        return self.current

    def monotonic(self) -> float:
        return self.current.timestamp()

    async def sleep(self, seconds: float) -> None:
        self.advance(seconds=seconds)

    def advance(self, **delta) -> datetime:
        self.current = self.current + timedelta(**delta)
        return self.current


class FakeBreachChecker:
    def __init__(self, breached: set[str] | None = None, fail: Exception | None = None):
        self.breached = breached or {"password123456", "correct horse battery staple"}
        self.fail = fail
        self.calls = 0

    async def is_breached(self, password: str) -> bool:
        self.calls += 1
        if self.fail is not None:
            raise self.fail
        return password in self.breached
