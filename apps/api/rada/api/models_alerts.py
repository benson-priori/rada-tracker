"""Public alert projections and the bounded keyset cursor of the HTTP list.

Internal payloads and tenant identifiers stay out of responses. Actor, tenant and
acknowledgement state are always derived by the existing authenticated procedures.
"""

import base64
import binascii
from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field, ValidationError

from rada.alerts.models import Alert, AlertStatus, Severity
from rada.api.security.models import ResponseModel, StrictModel
from rada.core.errors import Invalid


class AlertOut(ResponseModel):
    id: UUID
    vehicle_id: UUID | None
    plate: str | None
    kind: str
    severity: Severity
    title: str
    body: str
    status: AlertStatus
    occurrences: int
    raised_at: datetime
    last_seen_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None

    @classmethod
    def of(cls, alert: Alert) -> "AlertOut":
        return cls.model_validate({name: getattr(alert, name) for name in cls.model_fields})


class AlertsOut(ResponseModel):
    items: Annotated[list[AlertOut], Field(max_length=100)]
    next_cursor: str | None


class AlertsQuery(StrictModel):
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    cursor: Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")] | None = None
    status: AlertStatus | None = None
    kind: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    vehicle: UUID | None = None
    since: AwareDatetime | None = None


class AcknowledgeIn(StrictModel):
    """No client-defined actor, tenant, status or acknowledgement timestamp."""


class AlertCursor(StrictModel):
    at: AwareDatetime
    id: UUID

    @classmethod
    def read(cls, value: str | None) -> "AlertCursor | None":
        if value is None:
            return None
        try:
            raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
            return cls.model_validate_json(raw)
        except (ValueError, binascii.Error, ValidationError) as error:
            raise Invalid(code="cursor_invalid") from error

    def encoded(self) -> str:
        return base64.urlsafe_b64encode(self.model_dump_json().encode()).decode().rstrip("=")
