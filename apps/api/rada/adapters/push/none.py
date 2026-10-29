from collections.abc import Mapping

from rada.adapters.errors import HealthResult
from rada.adapters.push.port import (
    PushResult,
    validate_body,
    validate_data,
    validate_idempotency_key,
    validate_title,
    validate_token,
)


class NullPushGateway:
    name = "none"

    def __init__(self) -> None:
        self.suppressed = 0

    async def send(
        self, device_token: str, title: str, body: str, data: Mapping[str, str], idempotency_key: str
    ) -> PushResult:
        validate_token(device_token)
        validate_title(title)
        validate_body(body)
        validate_data(data)
        validate_idempotency_key(idempotency_key)
        self.suppressed += 1
        return PushResult("", False)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name, "push disabled; sends are validated and dropped", 0)
