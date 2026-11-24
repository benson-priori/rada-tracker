from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from rada.core.opday import NAIROBI
from rada.trips.norms import GPS, ODOMETER, Norm, NormConfig, NormTrip, learn, percentile

CONFIG = NormConfig((5, 10, 16, 20), 3, 120)
ROUTE = "alpha-bravo"
DAY = datetime(2026, 11, 2, tzinfo=NAIROBI)
SEVEN = DAY.replace(hour=7)


def local(hour: int, minute: int = 0) -> datetime:
    return DAY.replace(hour=hour, minute=minute)


def trip(
    at: datetime = SEVEN,
    *,
    minutes: float = 30,
    gps: int | None = 12000,
    odometer: tuple[int | None, int | None] = (None, None),
    status: str = "done",
    close: str | None = "arrived",
    stale: bool = False,
    route: str = ROUTE,
) -> NormTrip:
    end = at + timedelta(minutes=minutes)
    return NormTrip(uuid4(), route, at, end, status, close, stale, gps, *odometer)


@pytest.mark.parametrize(
    ("values", "q", "expected"),
    [
        ([7], 0.5, 7),
        ([7], 1, 7),
        ([10, 20], 0, 10),
        ([10, 20], 0.25, 12.5),
        ([10, 20], 0.5, 15),
        ([10, 20], 1, 20),
        ([1, 2, 3, 4], 0.25, 1.75),
        ([1, 2, 3, 4], 0.5, 2.5),
        ([1, 2, 3, 4], 0.75, 3.25),
    ],
)
def test_a_quantile_interpolates_linearly_between_the_closest_ranks(values, q, expected):
    assert percentile(values, q) == pytest.approx(expected)


@pytest.mark.parametrize(("values", "q"), [([], 0.5), ([1, 2], -0.1), ([1, 2], 1.5)])
def test_a_quantile_needs_values_and_a_q_in_0_to_1(values, q):
    with pytest.raises(ValueError):
        percentile(values, q)


def test_a_norms_quartiles_round_half_up_to_whole_seconds_and_metres():
    norm = Norm.of(ROUTE, 5, [(600.0, 1000, GPS), (1200.0, 3000, GPS)])

    assert (norm.duration_p25_s, norm.duration_p50_s, norm.duration_p75_s) == (750, 900, 1050)
    assert (norm.distance_p25_m, norm.distance_p50_m, norm.distance_p75_m) == (1500, 2000, 2500)
    assert Norm.of(ROUTE, 5, [(10.0, 1, GPS), (11.0, 2, GPS)]).duration_p25_s == 10
    assert Norm.of(ROUTE, 5, [(10.0, 1, GPS), (12.0, 2, GPS)]).duration_p25_s == 11
    assert Norm.of(ROUTE, 5, [(10.0, 1, GPS), (11.0, 3, GPS)]).distance_p75_m == 3


@pytest.mark.parametrize(
    ("at", "band"),
    [
        (local(4, 59), 20),
        (local(5), 5),
        (local(9, 59), 5),
        (local(10), 10),
        (local(15, 59), 10),
        (local(16), 16),
        (local(19, 59), 16),
        (local(20), 20),
        (local(23, 59), 20),
        (local(0), 20),
    ],
)
def test_a_trip_belongs_to_the_band_its_nairobi_departure_hour_falls_in(at, band):
    assert CONFIG.band(at) == band


def test_the_band_is_read_on_the_nairobi_clock_whatever_zone_the_time_comes_in():
    assert CONFIG.band(datetime(2026, 11, 2, 20, 59, tzinfo=UTC)) == 20
    assert CONFIG.band(datetime(2026, 11, 2, 21, 30, tzinfo=UTC)) == 20
    assert CONFIG.band(datetime(2026, 11, 3, 1, 59, tzinfo=UTC)) == 20
    assert CONFIG.band(datetime(2026, 11, 3, 2, 0, tzinfo=UTC)) == 5


def test_a_single_band_holds_the_whole_day():
    one = NormConfig((7,), 1, 120)

    assert {one.band(local(h)) for h in range(24)} == {7}


def test_the_settings_come_from_the_thresholds_row_sorted_and_a_missing_column_fails_loudly():
    row = {"norm_band_hours": [20, 5, 10, 5], "norm_min_trips": 4, "jump_kmh": 180, "min_sats": 4}

    assert NormConfig.from_thresholds(row) == NormConfig((5, 10, 20), 4, 180.0)
    for column in ("norm_band_hours", "norm_min_trips", "jump_kmh"):
        with pytest.raises(KeyError):
            NormConfig.from_thresholds({k: v for k, v in row.items() if k != column})


@pytest.mark.parametrize(
    ("hours", "min_trips", "max_kmh"), [((), 5, 120), ((24,), 5, 120), ((-1, 5), 5, 120), ((5,), 0, 120), ((5,), 5, 0)]
)
def test_settings_out_of_range_are_refused(hours, min_trips, max_kmh):
    with pytest.raises(ValueError):
        NormConfig(hours, min_trips, max_kmh)


def test_a_plausible_odometer_run_is_the_distance_over_gps():
    assert trip(odometer=(500_000, 520_000)).distance(120) == (20_000, ODOMETER)


@pytest.mark.parametrize(
    "odometer",
    [
        (520_000, 1_000),
        (500_000, 500_000),
        (500_000, 600_000),
        (500_000, None),
        (None, 520_000),
    ],
    ids=["reset", "zero", "too_fast", "no_arrival", "no_departure"],
)
def test_a_bad_odometer_run_falls_back_to_the_gps_distance(odometer):
    assert trip(odometer=odometer).distance(120) == (12_000, GPS)


def test_a_trip_with_no_usable_distance_feeds_no_band():
    lost = [trip(gps=g, odometer=(9, 9)) for g in (None, 0, 0, 0)]

    assert trip(gps=0).distance(120) is None
    assert learn(lost, NormConfig((5,), 1, 120)) == learn([], NormConfig((5,), 1, 120))


def test_a_band_is_labelled_odometer_only_when_every_distance_came_from_one():
    read = [trip(local(7, m), odometer=(1000, 21_000 + m)) for m in range(3)]
    mixed = [trip(local(11, m), odometer=(1000, 21_000 + m)) for m in range(2)] + [trip(local(11, 9))]

    norms = learn(read + mixed, CONFIG)

    assert [(n.band, n.distance_source) for n in norms.rows] == [(5, ODOMETER), (10, GPS)]
    assert norms.rows[0].distance_p50_m == 20_001


def test_norms_are_kept_per_route_and_band_and_a_thin_band_is_counted_but_not_published():
    morning = [trip(local(6, m), minutes=20 + m * 10, gps=10_000 + m * 1_000) for m in range(4)]
    evening = [trip(local(21, m), route="bravo-alpha") for m in range(3)]
    thin = [trip(local(12, m)) for m in range(2)]

    norms = learn(morning + thin + evening, CONFIG)

    assert [(n.route_key, n.band, n.trips) for n in norms.rows] == [("alpha-bravo", 5, 4), ("bravo-alpha", 20, 3)]
    assert (norms.counted, norms.thin) == (9, 1)
    assert norms.rows[0] == Norm(ROUTE, 5, 4, 1650, 2100, 2550, 10_750, 11_500, 12_250, GPS)


@pytest.mark.parametrize(
    "excluded",
    [
        {"status": "short"},
        {"status": "live", "close": None},
        {"stale": True},
        {"close": "returned_to_origin"},
        {"close": "stale"},
        {"minutes": 0},
    ],
    ids=["short", "live", "stale_close", "holding_loop", "other_close", "no_duration"],
)
def test_only_an_arrived_completed_trip_shapes_a_norm(excluded):
    counted = [trip(local(7, m)) for m in range(3)]

    norms = learn([*counted, trip(local(7, 30), **excluded)], CONFIG)

    assert (norms.counted, norms.rows[0].trips) == (3, 3)


def test_the_payload_is_the_rows_as_the_apply_takes_them():
    norms = learn([trip(local(7, m)) for m in range(3)], CONFIG)

    assert norms.payload() == [
        {
            "route_key": ROUTE,
            "band": 5,
            "trips": 3,
            "duration_p25_s": 1800,
            "duration_p50_s": 1800,
            "duration_p75_s": 1800,
            "distance_p25_m": 12000,
            "distance_p50_m": 12000,
            "distance_p75_m": 12000,
            "distance_source": "gps",
        }
    ]
