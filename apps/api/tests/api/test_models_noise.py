"""The noise-run shapes, offline: the kinds a screen may name, how the layers read on the office panel, what a run
looks like on a vehicle's day, and that the thresholds answer covers every threshold a caller may set. Which layer
wins is the database's, and pgTAP's to prove."""

from datetime import UTC, datetime
from typing import get_args
from uuid import uuid4

import pytest
from pydantic import ValidationError

from rada.api.models_engine_thresholds import ThresholdsOut
from rada.api.models_noise import (
    LayersOut,
    NoiseKind,
    NoiseRunsOut,
    PlatformVisibilityIn,
    VisibilityIn,
    VisibilityOut,
)
from rada.trips.events import NoiseKind as EngineNoiseKind
from rada.trips.models import THRESHOLD_NAMES
from rada.trips.noise import NOISE_KINDS, KindLayers, KindShown, NoiseRun

AT = datetime(2026, 11, 4, 6, tzinfo=UTC)


def test_a_screen_may_name_exactly_the_five_kinds_the_engine_records():
    assert get_args(NoiseKind) == NOISE_KINDS == ("loop", "garage", "car_wash", "fuel", "positioning")
    assert tuple(k.value for k in EngineNoiseKind) == NOISE_KINDS


def test_the_resolved_answer_keeps_every_kind_in_one_order():
    out = VisibilityOut.of([KindShown(kind=k, shown=k == "fuel", source="owner") for k in reversed(NOISE_KINDS)])
    assert [(i.kind, i.shown) for i in out.items] == [(k, k == "fuel") for k in reversed(NOISE_KINDS)]


def test_the_office_panel_reads_each_layer_and_what_the_database_resolved_and_never_says_who_decided():
    (out,) = LayersOut.of([KindLayers("loop", False, True, None, True)]).items
    assert out.model_dump() == {"kind": "loop", "platform": False, "fleet": True, "owner": None, "shown": True}


def test_a_fleet_sees_its_own_choice_and_never_which_office_layer_it_follows():
    (own,) = VisibilityOut.of([KindShown("fuel", True, "owner")]).items
    assert own.model_dump() == {"kind": "fuel", "shown": True, "owner": True}
    for office_layer in ("fleet", "platform"):
        (followed,) = VisibilityOut.of([KindShown("fuel", True, office_layer)]).items
        assert followed.model_dump() == {"kind": "fuel", "shown": True, "owner": None}


def test_a_write_names_one_known_kind_and_nothing_else():
    assert VisibilityIn(kind="garage", shown=None).shown is None
    with pytest.raises(ValidationError):
        VisibilityIn(kind="shopping", shown=True)
    with pytest.raises(ValidationError):
        VisibilityIn(kind="loop", shown=True, tenant_id=str(uuid4()))
    with pytest.raises(ValidationError):
        VisibilityIn(kind="loop", shown=True, scope="platform")


def test_the_platform_default_always_has_a_value():
    assert PlatformVisibilityIn(kind="loop", shown=False).shown is False
    with pytest.raises(ValidationError):
        PlatformVisibilityIn(kind="loop", shown=None)


def test_a_run_reads_as_a_place_a_time_and_a_loop_count():
    vehicle = uuid4()
    out = NoiseRunsOut.of(
        vehicle,
        [
            NoiseRun(
                kind="car_wash", zone="Mama Ngina car wash", exited_at=AT, returned_at=AT, distance_m=800, loops=1
            ),
            NoiseRun(kind="loop", zone="Kencom stage", exited_at=AT, returned_at=None, distance_m=None, loops=3),
        ],
    )
    assert out.vehicle_id == vehicle
    first, second = out.items
    assert (first.kind, first.place, first.distance_m, first.loops) == ("car_wash", "Mama Ngina car wash", 800, 1)
    assert (second.kind, second.ended_at, second.distance_m, second.loops) == ("loop", None, None, 3)


def test_the_thresholds_answer_covers_every_threshold_a_caller_may_set():
    """`ThresholdsOut` forbids unknown fields and is built from the whole dataclass, so a threshold added for engine
    v3 and left out here would raise on every read of the screen that sets it."""
    assert set(THRESHOLD_NAMES) <= set(ThresholdsOut.model_fields)
