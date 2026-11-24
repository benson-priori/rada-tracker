from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from rada.fleet.status import Spot, StatusRow, fleet_status, status_of

FIX = datetime(2026, 11, 24, 7, 48, tzinfo=UTC)
SINCE = datetime(2026, 11, 24, 7, 30, tzinfo=UTC)
BASE = StatusRow(
    uuid4(), "KDS 001A", "350000000000001", FIX, -1.28, 36.82, 90, 0, False, False, False, SINCE, "Example terminus"
)


@pytest.mark.parametrize(
    ("change", "kind"),
    [({"moving": True, "speed": 40}, "live"), ({}, "stopped"), ({"stale": True}, "offline")],
)
def test_a_reporting_vehicle_reads_live_stopped_or_offline_with_its_spot_since_and_place(change, kind):
    status = status_of(replace(BASE, **change))
    assert (status.status, status.unknown_reason, status.since, status.place_name) == (
        kind,
        None,
        SINCE,
        "Example terminus",
    )
    assert status.position == Spot(-1.28, 36.82, 90, change.get("speed", 0), FIX)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"imei": None, "time": None, "lat": None, "lon": None}, "no_tracker"),
        ({"time": None, "lat": None, "lon": None}, "never_reported"),
        ({"quarantined": True}, "unverified"),
    ],
)
def test_a_vehicle_without_a_status_to_share_is_unknown_and_off_the_map(change, reason):
    status = status_of(replace(BASE, **change))
    assert (status.status, status.unknown_reason, status.position, status.since, status.place_name) == (
        "unknown",
        reason,
        None,
        None,
        None,
    )


def test_an_out_of_range_heading_or_speed_reads_as_not_known():
    spot = status_of(replace(BASE, angle=400, speed=-1)).position
    assert spot is not None and (spot.heading, spot.speed_kmh) == (None, None)


def test_the_counts_cover_every_kind_even_when_none():
    fleet = fleet_status([BASE, replace(BASE, moving=True), replace(BASE, moving=True)])
    assert fleet.counts == {"live": 2, "stopped": 1, "offline": 0, "unknown": 0}
    assert [i.status for i in fleet.items] == ["stopped", "live", "live"]
