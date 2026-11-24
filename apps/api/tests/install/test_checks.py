"""The installer's live checks, pure: the tracker reports, its SIM is the stocked one, it sits within 100 m of the
technician's phone with a real fix, and the ignition wire answers on then off. Pending until the window ends. A
report counts by the database's rule (`install.check_evidence`): by when the server received it."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from rada.install import checks
from rada.install.checks import CheckConfig, PhoneFix, Report, TrackerFix, TrackerState
from rada.install.models import JobDeviceStatus

T0 = datetime(2026, 10, 23, 9, 0, tzinfo=UTC)
STAGE = (-1.2864, 36.8251)
NEAR = (-1.2864 + 0.0008, 36.8251)
FAR = (-1.2864 + 0.0012, 36.8251)


def at(s: int) -> datetime:
    return T0 + timedelta(seconds=s)


def state(online=True, seen=0, sim="8925402", attested="8925402", quarantined=False, attested_s=1) -> TrackerState:
    when = None if attested_s is None else at(attested_s)
    return TrackerState(online, None if seen is None else at(seen), sim, attested, quarantined, when)


def test_power_passes_on_a_report_received_in_the_last_minute_and_waits_then_fails_otherwise():
    assert checks.power(rep(50), T0, at(100)).result == "pass"
    late = checks.power(rep(0), T0, at(61))
    assert (late.result, late.reason) == ("pending", "not_reporting")
    assert checks.power(None, T0, at(599)).result == "pending"
    assert checks.power(None, T0, at(600)).result == "fail"
    assert checks.power(rep(-5), T0, at(10)).reason == "not_reporting"


def test_sim_passes_only_when_the_attested_card_is_the_stocked_one():
    assert checks.sim(state(), T0, at(1)).result == "pass"
    assert checks.sim(state(attested="8925499"), T0, at(1)).reason == "sim_mismatch"
    assert checks.sim(state(quarantined=True), T0, at(1)).result == "fail"
    assert checks.sim(state(attested=None), T0, at(10)).result == "pending"
    assert checks.sim(state(attested=None), T0, at(600)).result == "fail"


def fix(s: int, where=NEAR, sats=8, ignition=None, got: int | None = None) -> TrackerFix:
    return TrackerFix(at(s), where[0], where[1], sats, ignition, None, at(s if got is None else got))


def rep(s: int, got: int | None = None) -> Report:
    return Report(at(s), at(s if got is None else got))


PHONE = PhoneFix(*STAGE, accuracy_m=12, received_at=at(35))


def test_gps_passes_near_the_phone_and_records_no_phone_coordinates():
    out = checks.gps(fix(30), PHONE, T0, at(40))
    assert out.result == "pass" and 85 <= out.value["distance_m"] <= 95
    assert set(out.value) == {"distance_m", "sats", "fix_age_s", "phone_accuracy_m"}


def test_gps_far_from_the_phone_waits_then_fails():
    assert checks.gps(fix(30, FAR), PHONE, T0, at(40)).reason == "far_from_phone"
    assert checks.gps(fix(299, FAR), PHONE, T0, at(300)).result == "fail"


@pytest.mark.parametrize(
    ("tracker", "phone", "reason"),
    [
        (None, PHONE, "no_fix"),
        (TrackerFix(at(30), 0.0, 0.0, 9), PHONE, "no_fix"),
        (fix(30, sats=3), PHONE, "few_satellites"),
        (fix(-5), PHONE, "fix_stale"),
        (fix(30), None, "phone_position_unknown"),
        (fix(30), PhoneFix(*STAGE, accuracy_m=150, received_at=at(35)), "phone_position_unknown"),
        (fix(30), PhoneFix(*STAGE, accuracy_m=12, received_at=at(-1)), "phone_fix_stale"),
        (fix(30), PhoneFix(*STAGE, accuracy_m=12, received_at=at(41)), "phone_fix_stale"),
    ],
)
def test_gps_never_passes_on_evidence_it_cannot_trust(tracker, phone, reason):
    out = checks.gps(tracker, phone, T0, at(40))
    assert (out.result, out.reason) == ("pending", reason)


def test_gps_refuses_a_fix_older_than_a_minute():
    assert checks.gps(fix(10), PHONE, T0, at(71)).reason == "fix_stale"
    assert checks.gps(fix(90), PHONE, T0, at(96)).reason == "phone_fix_stale"


def test_gps_distance_limit_is_inclusive():
    d = checks.gps(fix(30), PHONE, T0, at(40)).value["distance_m"]
    assert checks.gps(fix(30), PHONE, T0, at(40), CheckConfig(gps_max_m=d)).result == "pass"
    assert checks.gps(fix(30), PHONE, T0, at(40), CheckConfig(gps_max_m=d - 1)).result == "pending"


def ign(*pairs: tuple[int, int], mv: int | None = None, got: int | None = None) -> list[TrackerFix]:
    return [TrackerFix(at(s), *NEAR, 8, v, mv, at(s if got is None else got)) for s, v in pairs]


def test_ignition_on_then_off_passes_with_both_times():
    out = checks.ignition(ign((10, 0), (40, 1), (90, 1), (120, 0)), T0, at(130))
    assert (out.result, out.value) == ("pass", {"on_at": at(40), "off_at": at(120)})


def test_a_vehicle_already_running_must_be_switched_off_first():
    assert checks.ignition(ign((-5, 1), (10, 1), (20, 1)), T0, at(30)).reason == "waiting_for_off"
    assert checks.ignition(ign((-5, 1), (10, 0)), T0, at(30)).reason == "waiting_for_on"
    assert checks.ignition(ign((-5, 1), (10, 0), (20, 1)), T0, at(30)).reason == "waiting_for_off"
    assert checks.ignition(ign((-5, 1), (10, 0), (20, 1), (30, 0)), T0, at(40)).result == "pass"


def test_an_unknown_start_needs_off_on_off():
    assert checks.ignition(ign((10, 1), (20, 0)), T0, at(30)).result == "pending"
    assert checks.ignition([], T0, at(30)).reason == "waiting_for_report"
    assert checks.ignition(ign((10, 0), (20, 1), (30, 0)), T0, at(40)).result == "pass"


def test_a_recent_off_report_before_the_window_is_the_off_edge_but_a_stale_one_is_not():
    on_off = ((40, 1), (120, 0))
    assert checks.ignition(ign((-30, 0), *on_off), T0, at(130)).result == "pass"
    stale = checks.ignition(ign((-1200, 0), *on_off), T0, at(130))
    assert (stale.result, stale.reason) == ("pending", "waiting_for_on")


def test_ignition_ignores_samples_after_the_window_and_sorts_late_arrivals():
    assert checks.ignition(ign((-30, 1), (-10, 0)), T0, at(10)).result == "pending"
    assert checks.ignition(ign((-10, 0), (20, 1), (301, 0)), T0, at(302)).result == "fail"
    assert checks.ignition(ign((120, 0), (40, 1), (-10, 0)), T0, at(130)).result == "pass"


def test_an_ignition_never_off_at_resting_voltage_fails_with_a_wiring_diagnosis():
    every_minute = [(s, 1) for s in range(0, 301, 60)]
    wired_to_battery = checks.ignition(ign(*every_minute, mv=23300), T0, at(301))
    assert (wired_to_battery.result, wired_to_battery.reason) == ("fail", "ignition_stuck_on")
    assert wired_to_battery.value == {"samples": 6, "max_voltage_mv": 23300, "check_wiring": True}

    engine_running = checks.ignition(ign(*every_minute, mv=28000), T0, at(301))
    assert (engine_running.reason, engine_running.value["check_wiring"]) == ("ignition_stuck_on", False)
    assert checks.ignition(ign(*every_minute), T0, at(301)).value["check_wiring"] is None
    assert checks.ignition(ign((10, 1)), T0, at(301)).reason == "waiting_for_off"


def test_a_sim_attestation_counts_only_when_made_during_this_job():
    assert checks.sim(state(attested_s=-60), T0, at(10)).reason == "attestation_stale"
    assert checks.sim(state(attested="8925499", attested_s=-60), T0, at(10)).result == "pending"
    assert checks.sim(state(attested_s=None), T0, at(10)).reason == "attestation_stale"
    assert checks.sim(state(attested_s=-60), T0, at(600)).result == "fail"
    assert checks.sim(state(attested_s=11), T0, at(10)).reason == "attestation_stale"


@pytest.mark.parametrize(
    "bad",
    [
        {"accuracy_m": 0},
        {"accuracy_m": -50},
        {"accuracy_m": float("nan")},
        {"accuracy_m": float("inf")},
        {"lat": float("nan")},
        {"lon": 181.0},
        {"received_at": datetime(2026, 10, 23, 9, 0)},
    ],
    ids=["accuracy-0", "accuracy-negative", "accuracy-nan", "accuracy-inf", "lat-nan", "lon-range", "naive"],
)
def test_a_phone_fix_that_cannot_be_true_is_refused_at_the_door(bad):
    good = {"lat": STAGE[0], "lon": STAGE[1], "accuracy_m": 12.0, "received_at": at(35)}
    with pytest.raises(ValueError, match="phone_fix_invalid"):
        PhoneFix(**{**good, **bad})


def test_a_tracker_fix_with_a_non_finite_coordinate_has_no_fix():
    assert not TrackerFix(at(1), float("nan"), 36.8, 9).has_fix
    assert checks.gps(TrackerFix(at(30), float("nan"), 36.8, 9), PHONE, T0, at(40)).reason == "no_fix"


def test_a_pending_outcome_cannot_be_recorded():
    pending = checks.power(None, T0, at(1))
    assert not pending.recordable
    with pytest.raises(ValueError, match="check_pending"):
        pending.args()


def test_a_recorded_outcome_carries_its_reason_and_iso_times():
    kind, result, value = checks.ignition(ign((-10, 0), (40, 1), (120, 0)), T0, at(130)).args()
    assert (kind, result) == ("ignition", "pass")
    assert json.loads(value) == {"on_at": at(40).isoformat(), "off_at": at(120).isoformat(), "reason": "on_then_off"}


@pytest.mark.parametrize(
    ("recorded", "received", "counts"),
    [
        (0, 0, True),
        (-120, 5, True),
        (-121, 5, False),
        (30, 900, True),
        (30, 901, False),
        (5, -1, False),
        (1200, 30, True),
        (1201, 30, False),
    ],
)
def test_a_report_counts_by_when_the_server_received_it(recorded, received, counts):
    assert rep(recorded, got=received).counts(T0) is counts


def test_a_report_with_no_time_of_receipt_never_counts():
    unknown = TrackerFix(at(30), *NEAR, 9, 0)
    assert not unknown.report.counts(T0) and not unknown.seeds(T0)
    assert checks.power(unknown.report, T0, at(40)).reason == "not_reporting"
    assert checks.gps(unknown, PHONE, T0, at(40)).reason == "fix_stale"
    cycle = [*ign((10, 0)), TrackerFix(at(20), *NEAR, 9, 1), *ign((30, 0))]
    assert checks.ignition(cycle, T0, at(40)).result == "pending"


def test_a_backlog_flushed_after_the_start_proves_nothing_and_is_named():
    out = checks.power(rep(-600, got=30), T0, at(40))
    assert (out.result, out.reason, out.value["behind_s"]) == ("pending", "clock_behind", 630)
    assert checks.gps(fix(-600, got=30), PHONE, T0, at(40)).reason == "clock_behind"
    flushed = checks.ignition(ign((-600, 0), (-590, 1), (-580, 0), got=5), T0, at(40))
    assert (flushed.result, flushed.reason) == ("pending", "waiting_for_report")


def test_ignition_counts_a_switch_only_when_it_arrived_inside_the_window():
    assert checks.ignition([*ign((10, 0), (40, 1)), *ign((120, 0), got=301)], T0, at(302)).result == "fail"


def test_the_ignition_seed_is_the_report_that_arrived_last_before_the_start():
    def rec(t: int, v: int, got: int) -> TrackerFix:
        return TrackerFix(at(t), *NEAR, 8, v, None, at(got))

    on_off = ign((40, 1), (120, 0))
    late_on = checks.ignition([rec(-100, 1, -10), rec(-50, 0, -50), *on_off], T0, at(130))
    assert (late_on.result, late_on.reason) == ("pending", "waiting_for_on")
    assert checks.ignition([rec(-100, 1, -50), rec(-50, 0, -10), *on_off], T0, at(130)).result == "pass"


def test_the_evidence_reach_is_the_databases():
    sql = (Path(__file__).parents[2] / "db/procs/install/015_check_evidence.sql").read_text(encoding="utf-8")
    assert "c.started_at + interval '15 minutes' as until" in sql and timedelta(minutes=15) == checks.REACH
    assert "s.at - interval '120 seconds'" in sql and timedelta(seconds=120) == checks.RECORDED_BEFORE
    assert "s.until + interval '5 minutes'" in sql and timedelta(minutes=5) == checks.CLOCK_AHEAD


def status(**over) -> JobDeviceStatus:
    base = {
        "imei": "354002396111001",
        "online": True,
        "last_seen": at(50),
        "sim_iccid": "8925402",
        "attested_iccid": "8925402",
        "attested_at": at(1),
        "quarantined": False,
        "time": at(50),
        "received_at": at(50),
        "lat": NEAR[0],
        "lon": NEAR[1],
        "sats": 8,
        "ignition": 0,
        "voltage_mv": None,
        "speed": 0,
        "power_started_at": T0,
        "ignition_started_at": T0,
        "gps_started_at": T0,
        "sim_started_at": T0,
        "at": at(55),
    }
    return JobDeviceStatus(**{**base, **over})


def test_judge_runs_each_check_from_the_reads_on_the_database_clock():
    assert checks.judge("power", status()).result == "pass"
    assert checks.judge("power", status(at=at(111))).reason == "not_reporting"
    assert checks.judge("sim", status()).result == "pass"
    assert checks.judge("gps", status(), phone=PHONE).result == "pass"
    assert checks.judge("ignition", status(), ign((10, 0), (20, 1), (30, 0))).result == "pass"
    silent = status(time=None, received_at=None, lat=None, lon=None, sats=None, ignition=None)
    assert checks.judge("power", silent).reason == "not_reporting"
    assert checks.judge("gps", silent, phone=PHONE).reason == "no_fix"
    held_back = status(time=at(-1200), received_at=at(50), lat=None, lon=None, sats=None, ignition=None)
    out = checks.judge("power", held_back)
    assert (out.reason, out.value["behind_s"]) == ("clock_behind", 1250)
    assert checks.judge("gps", held_back, phone=PHONE).reason == "no_fix"


def test_judge_refuses_a_window_not_begun_and_holds_a_quarantined_unit():
    with pytest.raises(ValueError, match="check_not_begun"):
        checks.judge("gps", status(gps_started_at=None))
    held = checks.judge("power", status(quarantined=True))
    assert (held.result, held.reason) == ("pending", "quarantined")
    assert checks.judge("power", status(quarantined=True, at=at(600))).result == "fail"
    assert checks.judge("sim", status(quarantined=True)).reason == "quarantined"
