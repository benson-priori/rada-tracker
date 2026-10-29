import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

RETRY_AFTER_MAX_SECONDS = 86_400


def whole_seconds(seconds: float | None) -> int | None:
    """A retry delay every caller can store as is: `None`, or whole seconds in 1..86400.

    Rounded up and clamped, because a provider's `Retry-After` can say 0, a fraction, `inf` or `1e400`; NaN
    carries no delay at all and becomes `None`.
    """
    if seconds is None or math.isnan(seconds):
        return None
    return math.ceil(min(max(seconds, 1.0), float(RETRY_AFTER_MAX_SECONDS)))


class AdapterError(Exception):
    code: str = "adapter_error"

    def __init__(
        self,
        code: str | None = None,
        message: str = "",
        *,
        detail: Mapping[str, Any] | None = None,
        retry_after: float | None = None,
    ):
        self.code = code or type(self).code
        self.detail: dict[str, Any] = dict(detail or {})
        self.retry_after = whole_seconds(retry_after)
        super().__init__(message or self.code)


class Temporary(AdapterError):
    code = "temporary"


class Permanent(AdapterError):
    code = "permanent"


class Indeterminate(AdapterError):
    code = "indeterminate"


class AdapterConfigError(Permanent):
    code = "adapter_config"


@dataclass(frozen=True)
class HealthResult:
    ok: bool
    adapter: str
    detail: str = ""
    latency_ms: int | None = None


@dataclass(frozen=True)
class RequestMeta:
    client_ip: str
    path_secret: str | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
