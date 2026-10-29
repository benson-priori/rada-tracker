import hmac
from datetime import datetime

from rada.adapters.errors import HealthResult
from rada.adapters.totp.port import DIGITS, DRIFT_STEPS, PERIOD_SECONDS, hotp, self_test, time_step, well_formed


class Rfc6238Verifier:
    name = "rfc6238"

    def __init__(self, period: int = PERIOD_SECONDS, digits: int = DIGITS, drift: int = DRIFT_STEPS):
        if period < 15 or digits not in (6, 8) or drift < 0 or drift > 2:
            raise ValueError("period at least 15 s, digits 6 or 8, drift 0 to 2 steps")
        self.period = period
        self.digits = digits
        self.drift = drift

    def verify(self, secret: bytes, code: str, at: datetime) -> int | None:
        if not secret or not well_formed(code, self.digits):
            return None
        now = time_step(at, self.period)
        candidates = [now] + [s for d in range(1, self.drift + 1) for s in (now - d, now + d)]
        matched: int | None = None
        for step in candidates:
            if hmac.compare_digest(hotp(secret, step, self.digits), code) and matched is None:
                matched = step
        return matched

    async def healthcheck(self) -> HealthResult:
        if not self_test():
            return HealthResult(False, self.name, "rfc6238_self_test_failed", 0)
        return HealthResult(True, self.name, f"period {self.period}s, {self.digits} digits, drift {self.drift}", 0)
