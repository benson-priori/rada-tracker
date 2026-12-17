"""Public alert projections and the bounded keyset cursor of the HTTP list.

Internal payloads and tenant identifiers stay out of responses. Actor, tenant and
acknowledgement state are always derived by the existing authenticated procedures.
"""

import base64
import binascii
from dataclasses import asdict
from datetime import datetime, time
from typing import Annotated
from uuid import UUID

from pydantic import AwareDatetime, Field, StrictBool, StrictInt, ValidationError

from rada.alerts.models import Alert, AlertRules, AlertStatus, AlertSwitch, Severity
from rada.api.security.models import ResponseModel, StrictModel, Version
from rada.core.errors import Invalid

ClockTime = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", examples=["05:00"])]
"""A Nairobi wall-clock time as HH:MM."""


class AlertOut(ResponseModel):
    """`vehicle_id` opens the vehicle the alert is about (null for a fleet-wide one). `place` names where it happened
    for kinds that keep one: the terminus of an `idle_at_terminus`. `since` is when the condition began: the end of
    the last trip for `idle_at_terminus` ("no trip since"), the tracker's last report for `tracker_silent`; null for
    other kinds. `reason` is why it began, when known: `power_lost` when a silent tracker's last report came without
    the vehicle's power. A client shows a reason it does not know as if it were null."""

    id: UUID
    vehicle_id: UUID | None
    plate: str | None
    kind: str
    severity: Severity
    title: str
    body: str
    place: str | None
    since: datetime | None
    reason: str | None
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


class AlertPreferencesOut(ResponseModel):
    """The signed-in member's own alert switches in the fleet of the session. A kind turned off is neither sent to
    them (SMS or push) nor listed for them; the alert itself is still raised and opens by its id."""

    idle_at_terminus: bool
    tracker_silent: bool

    @classmethod
    def of(cls, switches: list[AlertSwitch]) -> "AlertPreferencesOut":
        known = {s.kind: s.enabled for s in switches if s.kind in cls.model_fields}
        return cls.model_validate(known)


class AlertPreferencesIn(StrictModel):
    """Every switch is named: a missing one is a 400 `invalid`, never a reset to on."""

    idle_at_terminus: StrictBool
    tracker_silent: StrictBool


class AlertRulesOut(ResponseModel):
    """The thresholds of the alert rules, read by the worker on every run. `version` is what a change is made over."""

    version: int
    tracker_silent_minutes: int
    tracker_parked_minutes: int
    tracker_power_lost_volts: int
    idle_factor_pct: int
    idle_min_minutes: int
    idle_min_samples: int
    idle_lookback_days: int
    idle_day_start: ClockTime
    idle_day_end: ClockTime
    updated_at: datetime
    updated_by: UUID | None

    @classmethod
    def of(cls, rules: AlertRules) -> "AlertRulesOut":
        values = asdict(rules)
        values["idle_day_start"] = rules.idle_day_start.strftime("%H:%M")
        values["idle_day_end"] = rules.idle_day_end.strftime("%H:%M")
        return cls.model_validate(values)


class AlertRulesIn(StrictModel):
    """Every threshold, over the version read. The database checks each range and answers 400 `rules_invalid`:
    silent 10..1440 minutes, parked from silent to 1440, power lost 1..20 volts, factor 100..1000 percent, floor
    5..600 minutes, samples 3..1000, look-back 7..90 days, and a day start before its end (Nairobi wall-clock). A
    newer version answers 409 `rules_stale`."""

    expected_version: Version
    tracker_silent_minutes: StrictInt
    tracker_parked_minutes: StrictInt
    tracker_power_lost_volts: StrictInt
    idle_factor_pct: StrictInt
    idle_min_minutes: StrictInt
    idle_min_samples: StrictInt
    idle_lookback_days: StrictInt
    idle_day_start: ClockTime
    idle_day_end: ClockTime

    def rules(self) -> dict[str, object]:
        values = self.model_dump(exclude={"expected_version"})
        values["idle_day_start"] = time.fromisoformat(self.idle_day_start)
        values["idle_day_end"] = time.fromisoformat(self.idle_day_end)
        return values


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
