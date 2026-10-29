from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from rada.adapters.errors import HealthResult
from rada.adapters.push.port import (
    PushIndeterminate,
    PushPermanent,
    PushResult,
    PushTemporary,
    validate_body,
    validate_data,
    validate_idempotency_key,
    validate_title,
    validate_token,
)

FailureKind = Literal["temporary", "permanent", "indeterminate"]
_FAILURES = {"temporary": PushTemporary, "permanent": PushPermanent, "indeterminate": PushIndeterminate}


@dataclass(frozen=True)
class FakePush:
    device_token: str
    title: str
    body: str
    data: tuple[tuple[str, str], ...]
    idempotency_key: str
    result: PushResult


class FakePushGateway:
    name = "fake"

    def __init__(self) -> None:
        self.sent: list[FakePush] = []
        self.healthy = True
        self._by_key: dict[str, FakePush] = {}
        self._failures: list[FailureKind] = []
        self._seq = 0

    def fail_next(self, kind: FailureKind, times: int = 1) -> None:
        self._failures.extend([kind] * times)

    async def send(
        self, device_token: str, title: str, body: str, data: Mapping[str, str], idempotency_key: str
    ) -> PushResult:
        token = validate_token(device_token)
        title = validate_title(title)
        body = validate_body(body)
        payload = tuple(sorted(validate_data(data).items()))
        key = validate_idempotency_key(idempotency_key)
        prior = self._by_key.get(key)
        if prior is not None:
            if (prior.device_token, prior.title, prior.body, prior.data) != (token, title, body, payload):
                raise PushPermanent("idempotency_key_reused", "idempotency key was used for a different push")
            return prior.result
        if self._failures:
            kind = self._failures.pop(0)
            raise _FAILURES[kind](f"fake_{kind}", f"fake {kind} failure")
        self._seq += 1
        record = FakePush(token, title, body, payload, key, PushResult(f"fake-push-{self._seq:06d}", True))
        self.sent.append(record)
        self._by_key[key] = record
        return record.result

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, self.name, "" if self.healthy else "forced unhealthy", 0)
