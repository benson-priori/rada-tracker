from datetime import UTC, datetime, timedelta

from rada.trips.positions import Position
from rada.trips.track import TrackRules, draw

T0 = datetime(2026, 11, 24, 6, 0, tzinfo=UTC)
METRE = 1 / 111_320


def fix(seconds, north_m=0.0, east_m=0.0, sats=9, quarantined=False, seq=0):
    return Position(
        seq,
        T0 + timedelta(seconds=seconds),
        -1.28 + north_m * METRE,
        36.82 + east_m * METRE,
        30,
        sats,
        quarantined=quarantined,
    )


def straight(n, step_m=50, every_s=10):
    return [fix(i * every_s, north_m=i * step_m, seq=i) for i in range(n)]


def test_no_fixes_draws_nothing_and_has_no_ends():
    line = draw([])
    assert (line.points, line.start, line.end, line.fixes_read, line.fixes_dropped) == ((), None, None, 0, 0)


def test_invalid_quarantined_and_low_satellite_fixes_are_dropped():
    good = straight(3)
    bad = [fix(5, sats=2), fix(6, quarantined=True), Position(9, T0 + timedelta(seconds=7), 0.0, 0.0, 0, 9)]
    line = draw([good[0], *bad, good[1], good[2]])
    assert (line.fixes_read, line.fixes_dropped) == (6, 3)
    assert line.start == good[0] and line.end == good[2]


def test_a_repeated_or_backward_fix_is_a_duplicate_and_dropped():
    a, b = straight(2)
    line = draw([a, b, fix(10, north_m=50), fix(5, north_m=20)])
    assert line.fixes_dropped == 2 and line.points == (a, b)


def test_a_speed_spike_is_dropped_and_the_track_carries_on():
    a, b, c = straight(3)
    spike = fix(15, east_m=5000)
    line = draw([a, b, spike, c])
    assert spike not in line.points and line.end == c and line.fixes_dropped == 1


def test_a_real_jump_reanchors_after_the_refusal_limit():
    rules = TrackRules(reanchor_after=1)
    far = [fix(10 + i, east_m=8000 + i * 10, seq=i) for i in range(3)]
    line = draw([fix(0), *far], rules)
    assert line.fixes_dropped == 1 and line.end == far[-1]


def test_a_straight_line_simplifies_to_its_two_ends():
    fixes = straight(50)
    assert draw(fixes).points == (fixes[0], fixes[-1])


def test_a_corner_beyond_ten_metres_is_kept():
    corner = fix(20, north_m=100, east_m=0, seq=2)
    fixes = [
        fix(0, seq=0),
        fix(10, north_m=50, seq=1),
        corner,
        fix(30, north_m=100, east_m=50, seq=3),
        fix(40, north_m=100, east_m=100, seq=4),
    ]
    assert corner in draw(fixes).points


def test_a_long_zigzag_is_capped_and_keeps_both_ends():
    fixes = [fix(i * 10, north_m=i * 40, east_m=(i % 2) * 200, seq=i) for i in range(2000)]
    line = draw(fixes)
    assert len(line.points) <= 500
    assert line.start == fixes[0] and line.end == fixes[-1]
