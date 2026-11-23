from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from typing import Any, Literal

from rada.core.geo import distance_m
from rada.core.records import jsonb
from rada.install.models import CheckKind, JobDeviceStatus, WindowKind

Result = Literal["pass", "fail", "pending"]

REACH = timedelta(minutes=15)
RECORDED_BEFORE = timedelta(seconds=120)
CLOCK_AHEAD = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class CheckConfig:
    online_within_s: int = 60
    connect_window_s: int = 600
    gps_window_s: int = 300
    gps_max_m: float = 100.0
    gps_fresh_s: int = 60
    min_sats: int = 4
    phone_accuracy_max_m: float = 100.0
    phone_fresh_s: int = 60
    ignition_window_s: int = 300
    sim_window_s: int = 600
    charging_12v_mv: int = 13300
    charging_24v_mv: int = 26600
    system_24v_above_mv: int = 18000

    def window_s(self, kind: WindowKind) -> int:
        return {
            "power": self.connect_window_s,
            "ignition": self.ignition_window_s,
            "gps": self.gps_window_s,
            "sim": self.sim_window_s,
        }[kind]


DEFAULT = CheckConfig()


@dataclass(frozen=True, slots=True)
class Report:
    """When a tracker report was recorded, on the device's clock, and received, on the server's."""

    time: datetime
    received_at: datetime | None

    def counts(self, started_at: datetime) -> bool:
        """Evidence for a window by the database's rule (`install.check_evidence`): received by the server since the
        start and within 15 minutes of it, and recorded no earlier than 120 s before it, so a backlog the unit
        flushes on connect proves nothing. A report with no time of receipt never counts."""
        if self.received_at is None:
            return False
        return (
            started_at <= self.received_at <= started_at + REACH
            and started_at - RECORDED_BEFORE <= self.time <= started_at + REACH + CLOCK_AHEAD
        )

    def behind_s(self, started_at: datetime) -> int | None:
        """How far behind the server a report that arrived in the window was recorded, when that is why it does not
        count: the tracker's clock is wrong, or, for as long as it lasts, the unit is still sending a backlog."""
        if self.received_at is None or not started_at <= self.received_at <= started_at + REACH:
            return None
        if self.time >= started_at - RECORDED_BEFORE:
            return None
        return int((self.received_at - self.time).total_seconds())


@dataclass(frozen=True, slots=True)
class TrackerFix:
    time: datetime
    lat: float
    lon: float
    sats: int
    ignition: int | None = None
    voltage_mv: int | None = None
    received_at: datetime | None = None
    speed: int | None = None

    @property
    def has_fix(self) -> bool:
        return _on_earth(self.lat, self.lon) and (self.lat, self.lon) != (0, 0)

    @property
    def report(self) -> Report:
        return Report(self.time, self.received_at)

    def seeds(self, started_at: datetime) -> bool:
        """Could be the ignition state the window starts from: received in the 120 s before the start, and recorded
        no earlier than that."""
        if self.received_at is None or self.ignition is None:
            return False
        return (
            started_at - RECORDED_BEFORE <= self.received_at < started_at
            and started_at - RECORDED_BEFORE <= self.time <= started_at + CLOCK_AHEAD
        )


@dataclass(frozen=True, slots=True)
class PhoneFix:
    """The technician's phone position, with the time the server received it: the phone's own clock and an
    accuracy of 0 or less prove nothing, so neither is accepted."""

    lat: float
    lon: float
    accuracy_m: float
    received_at: datetime

    def __post_init__(self) -> None:
        if not _on_earth(self.lat, self.lon) or not (isfinite(self.accuracy_m) and self.accuracy_m > 0):
            raise ValueError("phone_fix_invalid")
        if self.received_at.tzinfo is None:
            raise ValueError("phone_fix_invalid")


@dataclass(frozen=True, slots=True)
class TrackerState:
    online: bool
    last_seen: datetime | None
    sim_iccid: str | None
    attested_iccid: str | None
    quarantined: bool
    attested_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    kind: CheckKind
    result: Result
    reason: str
    value: dict[str, Any] = field(default_factory=dict)

    @property
    def recordable(self) -> bool:
        return self.result != "pending"

    def args(self) -> tuple[str, str, str]:
        if not self.recordable:
            raise ValueError("check_pending")
        return self.kind, self.result, jsonb(self.value, reason=self.reason)


def _expired(started_at: datetime, now: datetime, window_s: int) -> bool:
    return now - started_at >= timedelta(seconds=window_s)


def _waiting(kind: CheckKind, started_at: datetime, now: datetime, window_s: int, reason: str, **value: Any):
    result: Result = "fail" if _expired(started_at, now, window_s) else "pending"
    return CheckOutcome(kind, result, reason, value)


def power(report: Report | None, started_at: datetime, now: datetime, cfg: CheckConfig = DEFAULT) -> CheckOutcome:
    """Pass on a report that counts for the window and arrived in the last minute."""
    received = None if report is None else report.received_at
    age = None if received is None else int((now - received).total_seconds())
    if report is not None and report.counts(started_at) and age is not None and age <= cfg.online_within_s:
        return CheckOutcome("power", "pass", "reporting", {"age_s": max(age, 0)})
    behind = None if report is None else report.behind_s(started_at)
    if behind is not None:
        return _waiting("power", started_at, now, cfg.connect_window_s, "clock_behind", behind_s=behind)
    return _waiting("power", started_at, now, cfg.connect_window_s, "not_reporting", age_s=age)


def sim(state: TrackerState, started_at: datetime, now: datetime, cfg: CheckConfig = DEFAULT) -> CheckOutcome:
    """An attestation made before this job proves nothing about this mount, so it waits like none."""
    if state.quarantined:
        return CheckOutcome("sim", "fail", "quarantined")
    if state.attested_iccid is None:
        return _waiting("sim", started_at, now, cfg.sim_window_s, "not_attested")
    if state.attested_at is None or not started_at <= state.attested_at <= now:
        return _waiting("sim", started_at, now, cfg.sim_window_s, "attestation_stale")
    if state.attested_iccid == state.sim_iccid:
        return CheckOutcome("sim", "pass", "attested")
    return CheckOutcome("sim", "fail", "sim_mismatch")


def gps(
    fix: TrackerFix | None,
    phone: PhoneFix | None,
    started_at: datetime,
    now: datetime,
    cfg: CheckConfig = DEFAULT,
) -> CheckOutcome:
    def wait(reason: str, **value: Any) -> CheckOutcome:
        return _waiting("gps", started_at, now, cfg.gps_window_s, reason, **value)

    if fix is None or not fix.has_fix:
        return wait("no_fix")
    fix_age = int((now - fix.time).total_seconds())
    if fix.sats < cfg.min_sats:
        return wait("few_satellites", sats=fix.sats)
    behind = fix.report.behind_s(started_at)
    if behind is not None:
        return wait("clock_behind", behind_s=behind)
    if fix_age > cfg.gps_fresh_s or not fix.report.counts(started_at):
        return wait("fix_stale", fix_age_s=fix_age)
    if phone is None or phone.accuracy_m > cfg.phone_accuracy_max_m:
        return wait("phone_position_unknown")
    phone_age = int((now - phone.received_at).total_seconds())
    if not started_at <= phone.received_at <= now or phone_age > cfg.phone_fresh_s:
        return wait("phone_fix_stale", phone_age_s=phone_age)
    d = round(distance_m(fix.lat, fix.lon, phone.lat, phone.lon))
    value = {
        "distance_m": d,
        "sats": fix.sats,
        "fix_age_s": max(fix_age, 0),
        "phone_accuracy_m": round(phone.accuracy_m),
    }
    if d <= cfg.gps_max_m:
        return CheckOutcome("gps", "pass", "near_phone", value)
    return wait("far_from_phone", **value)


def ignition(
    samples: Iterable[TrackerFix], started_at: datetime, now: datetime, cfg: CheckConfig = DEFAULT
) -> CheckOutcome:
    """Pass on a switch to on followed by a switch to off, both inside the window, after an off the tracker saw: in
    the window, or as the report that arrived last in the 120 s before it. A stale "off" from before the window
    could hide a vehicle already running, whose single switch to off would then pass. Inside means it counts for
    the window (`TrackerFix.counts`) and arrived before the window ended; the order is the device's."""
    end = started_at + timedelta(seconds=cfg.ignition_window_s)
    known = [s for s in samples if s.ignition is not None]
    inside = sorted((s for s in known if s.report.counts(started_at) and s.received_at <= end), key=lambda f: f.time)
    seed = max((s for s in known if s.seeds(started_at)), key=lambda f: (f.received_at, f.time), default=None)
    seen: list[tuple[int, datetime]] = []
    for s in sorted(([seed] if seed else []) + inside, key=lambda f: f.time):
        v = 1 if s.ignition else 0
        if not seen or seen[-1][0] != v:
            seen.append((v, s.time))
    for i in range(len(seen) - 2):
        if seen[i][0] == 0:
            return CheckOutcome("ignition", "pass", "on_then_off", {"on_at": seen[i + 1][1], "off_at": seen[i + 2][1]})
    if _expired(started_at, now, cfg.ignition_window_s) and len(inside) > 1 and all(s.ignition for s in inside):
        return CheckOutcome("ignition", "fail", "ignition_stuck_on", _stuck_on(inside, cfg))
    state = "on" if seen and seen[-1][0] == 1 else "off" if seen else "unknown"
    return _waiting("ignition", started_at, now, cfg.ignition_window_s, "waiting_for_" + _next(seen), state=state)


def judge(
    kind: WindowKind,
    status: JobDeviceStatus,
    positions: Iterable[TrackerFix] = (),
    phone: PhoneFix | None = None,
    cfg: CheckConfig = DEFAULT,
) -> CheckOutcome:
    """One check from the two reads (`install.job_device_status`, and `install.job_positions` for ignition), on the
    database's clock, `status.at`, which the windows were started on; never the API host's. A quarantined unit's
    reports prove nothing, so its telemetry checks wait for the quarantine to be cleared."""
    started_at = status.started_at(kind)
    if started_at is None:
        raise ValueError("check_not_begun")
    now = status.at
    if kind == "sim":
        return sim(tracker_state(status), started_at, now, cfg)
    if status.quarantined:
        return _waiting(kind, started_at, now, cfg.window_s(kind), "quarantined")
    if kind == "ignition":
        return ignition(positions, started_at, now, cfg)
    if kind == "power":
        return power(latest_report(status), started_at, now, cfg)
    return gps(latest_fix(status), phone, started_at, now, cfg)


def tracker_state(status: JobDeviceStatus) -> TrackerState:
    return TrackerState(
        status.online, status.last_seen, status.sim_iccid, status.attested_iccid, status.quarantined, status.attested_at
    )


def latest_report(status: JobDeviceStatus) -> Report | None:
    """The latest report's times, which the read gives even when it holds the position back."""
    return None if status.time is None else Report(status.time, status.received_at)


def latest_fix(status: JobDeviceStatus) -> TrackerFix | None:
    if status.time is None or status.lat is None or status.lon is None:
        return None
    return TrackerFix(
        status.time,
        status.lat,
        status.lon,
        status.sats or 0,
        status.ignition,
        status.voltage_mv,
        status.received_at,
        status.speed,
    )


def _stuck_on(samples: list[TrackerFix], cfg: CheckConfig) -> dict[str, Any]:
    """Ignition reported on for the whole window. If the supply never rose to charging level, the engine was not
    running either, so the ignition input is likely wired to a permanent feed."""
    volts = [s.voltage_mv for s in samples if s.voltage_mv is not None]
    if not volts:
        return {"samples": len(samples), "max_voltage_mv": None, "check_wiring": None}
    top = max(volts)
    charging = cfg.charging_24v_mv if top > cfg.system_24v_above_mv else cfg.charging_12v_mv
    return {"samples": len(samples), "max_voltage_mv": top, "check_wiring": top < charging}


def _next(seen: list[tuple[int, datetime]]) -> str:
    if not seen:
        return "report"
    return "on" if seen[-1][0] == 0 else "off"


def _on_earth(lat: float, lon: float) -> bool:
    return isfinite(lat) and isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
