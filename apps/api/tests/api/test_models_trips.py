import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError

from rada.api.models_trips import CloseReason, TripDetailOut, TripOut, TripReason
from rada.trips.events import CloseReason as EngineCloseReason
from rada.trips.models import Trip, TripCheckpoint
from rada.trips.routes import LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT

AT = datetime(2026, 11, 3, 6, tzinfo=UTC)
CLOSED = Trip(
    id=uuid4(),
    tenant_id=uuid4(),
    vehicle_id=uuid4(),
    plate="KDA 001A",
    imei=None,
    status="short",
    started_at=AT,
    ended_at=AT,
    start_zone=None,
    end_zone=None,
    via=[],
    far_point=None,
    distance_m=0,
    duration_s=0,
    max_speed=0,
    stops=0,
    route_key="a-b",
    zone_set_version=None,
    engine_version=2,
    stale_close=False,
    expected_cents=None,
    taken_cents=None,
    close_reason="gap",
    reasons=[],
    threshold_version=None,
    departure_odometer_m=None,
    arrival_odometer_m=None,
    km_source=None,
    checkpoints_passed=None,
    checkpoints_total=None,
)


def test_the_history_names_every_reason_an_engine_or_the_stale_job_closes_a_trip_for():
    assert set(get_args(CloseReason)) == {*EngineCloseReason, "stale"}


@pytest.mark.parametrize("reason", [*EngineCloseReason, "stale"])
def test_a_trip_is_served_whatever_reason_closed_it(reason):
    assert TripOut.of(replace(CLOSED, close_reason=str(reason))).close_reason == reason


DB = Path(__file__).resolve().parents[2] / "db"


def reasons_accepted(path: str) -> set[str]:
    [listed] = re.findall(r"reasons <@ array\[([^\]]*)\]", (DB / path).read_text(encoding="utf-8"))
    return set(re.findall(r"'(\w+)'", listed))


@pytest.mark.parametrize(
    "path", ["migrations/0064_trips_engine_v3.sql", "procs/trips/009_trip_reasons.sql"], ids=["check", "apply"]
)
def test_the_detail_names_exactly_the_partial_reasons_the_database_accepts(path):
    assert set(get_args(TripReason)) == reasons_accepted(path)


def test_the_detail_names_the_reasons_a_route_judges_and_refuses_any_other():
    assert {LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT} <= set(get_args(TripReason))
    with pytest.raises(ValidationError):
        TripDetailOut.of_trip(replace(CLOSED, reasons=["off_the_map"]), [])


DETAIL_ONLY = {"route_key", "checkpoints_passed", "checkpoints_total", "reasons", "checkpoints"}


def test_a_trip_detail_is_the_list_item_and_what_judged_it_with_each_checkpoint_in_the_order_given():
    judged = replace(
        CLOSED,
        close_reason="arrived",
        reasons=[LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT],
        checkpoints_passed=1,
        checkpoints_total=2,
    )
    passed, missed = TripCheckpoint(1, -1.28, 36.82, AT, True), TripCheckpoint(2, -1.29, 36.83, None, False)
    detail = TripDetailOut.of_trip(judged, [passed, missed]).model_dump()
    assert set(detail) == set(TripOut.model_fields) | DETAIL_ONLY
    assert {k: v for k, v in detail.items() if k not in DETAIL_ONLY} == TripOut.of(judged).model_dump()
    assert "route_key" not in TripOut.model_fields
    assert detail["route_key"] == "a-b"
    assert (detail["checkpoints_passed"], detail["checkpoints_total"]) == (1, 2)
    assert detail["reasons"] == [LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT]
    assert detail["checkpoints"] == [
        {"idx": 1, "lat": -1.28, "lon": 36.82, "passed_at": AT, "counted": True},
        {"idx": 2, "lat": -1.29, "lon": 36.83, "passed_at": None, "counted": False},
    ]


def test_a_trip_no_route_judged_has_no_checkpoints_and_null_counts():
    detail = TripDetailOut.of_trip(CLOSED, []).model_dump()
    assert [detail[k] for k in ("checkpoints_passed", "checkpoints_total", "reasons", "checkpoints")] == [
        None,
        None,
        [],
        [],
    ]
