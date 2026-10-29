import hmac
from datetime import datetime

from rada.adapters.errors import HealthResult
from rada.adapters.totp.port import PERIOD_SECONDS, time_step, well_formed


class FakeTotpVerifier:
    name = "fake"

    def __init__(self, accepted: str = "123456", period: int = PERIOD_SECONDS):
        self.accepted = accepted
        self.period = period
        self.attempts: list[str] = []

    def verify(self, secret: bytes, code: str, at: datetime) -> int | None:
        self.attempts.append(code)
        if not secret or not well_formed(code) or not hmac.compare_digest(code, self.accepted):
            return None
        return time_step(at, self.period)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name, "accepts one fixed code", 0)
