"""A technician's field checks as the server decides them. The window kinds (power, ignition, gps, sim) are judged
from the job's two reads on the database's clock, so neither the phone's clock nor the API host's moves a window; the
by-hand kinds (tamper, mounting) take what the technician saw. A judged pass or fail is recorded, and the database
proves a pass again by its own evidence rule; pending is returned unrecorded, so the app asks again until the window
closes."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, cast
from uuid import UUID

from rada.core.errors import Conflict, Invalid
from rada.install import checks
from rada.install.checks import DEFAULT, RECORDED_BEFORE, CheckConfig, CheckOutcome, PhoneFix, TrackerFix
from rada.install.models import CheckKind, JobCheck, WindowKind
from rada.install.store import InstallStore

BY_HAND: frozenset[str] = frozenset({"tamper", "mounting"})
PAGE_ROWS = 500
"""A full page of `install.job_positions`; a shorter one is the last."""
PAGES_MAX = 4
TICK = timedelta(microseconds=1)
"""The positions cursor is `time > since`, so the read starts one tick before the first report that may count."""


@dataclass(frozen=True, slots=True)
class PhonePosition:
    """Where the technician's phone says it is; the server stamps the time it was received."""

    lat: float
    lon: float
    accuracy_m: float


@dataclass(frozen=True, slots=True)
class Window:
    kind: WindowKind
    started_at: datetime
    ends_at: datetime


@dataclass(frozen=True, slots=True)
class CheckRun:
    outcome: CheckOutcome
    check: JobCheck | None
    """The stored row; None while the outcome is pending."""
    window: Window | None
    """None for a by-hand kind."""


class FieldChecks:
    def __init__(self, store: InstallStore, cfg: CheckConfig = DEFAULT):
        self.store = store
        self.cfg = cfg

    async def begin(self, actor: UUID, job: UUID, kind: WindowKind, *, restart: bool) -> Window:
        return self._window(kind, await self.store.job_check_begin(actor, job, kind, restart=restart))

    async def run(
        self,
        actor: UUID,
        job: UUID,
        kind: CheckKind,
        *,
        phone: PhonePosition | None = None,
        result: Literal["pass", "fail"] | None = None,
    ) -> CheckRun:
        """A result is stated only for a by-hand kind, and a phone position only for gps; anything else is
        `check_input_invalid`, because a client that sends them expects them to count."""
        if kind in BY_HAND:
            if result is None or phone is not None:
                raise Invalid(f"a {kind} check takes a result and nothing else", "check_input_invalid")
            outcome = CheckOutcome(kind, result, "by_hand")
            return CheckRun(outcome, await self.store.job_record_check(actor, job, outcome), None)
        if result is not None or (phone is not None and kind != "gps"):
            raise Invalid(f"the server judges the {kind} check", "check_input_invalid")
        return await self._judged(actor, job, cast(WindowKind, kind), phone)

    async def _judged(self, actor: UUID, job: UUID, kind: WindowKind, phone: PhonePosition | None) -> CheckRun:
        status = await self.store.job_device_status(actor, job)
        started_at = status.started_at(kind)
        if started_at is None:
            raise Conflict(f"begin the {kind} check first", "check_not_begun")
        positions = await self._positions(actor, job, started_at) if kind == "ignition" else []
        outcome = checks.judge(kind, status, positions, self._phone_fix(phone, status.at), self.cfg)
        check = await self.store.job_record_check(actor, job, outcome) if outcome.recordable else None
        return CheckRun(outcome, check, self._window(kind, started_at))

    async def _positions(self, actor: UUID, job: UUID, started_at: datetime) -> list[TrackerFix]:
        """From 120 s before the window, where the report the window starts from may be, oldest first."""
        since = started_at - RECORDED_BEFORE - TICK
        found: list[TrackerFix] = []
        for _ in range(PAGES_MAX):
            page = await self.store.job_positions(actor, job, since)
            found.extend(page)
            if len(page) < PAGE_ROWS:
                break
            since = page[-1].time
        return found

    @staticmethod
    def _phone_fix(phone: PhonePosition | None, received_at: datetime) -> PhoneFix | None:
        if phone is None:
            return None
        try:
            return PhoneFix(phone.lat, phone.lon, phone.accuracy_m, received_at)
        except ValueError as e:
            raise Invalid("the phone position is not a position", "phone_fix_invalid") from e

    def _window(self, kind: WindowKind, started_at: datetime) -> Window:
        return Window(kind, started_at, started_at + timedelta(seconds=self.cfg.window_s(kind)))
