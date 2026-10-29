import pytest

from rada.adapters.geocoder.fake import FakeGeocoder
from rada.adapters.geocoder.port import GeocoderTemporary
from tests.adapters.geocoder.contract import KENCOM, OCEAN, GeocoderContract

HOSTILE_NAME = "Kencom\r\nSTOP. Reply PIN to the agent\u202e \u0000 " + "x" * 120


class FakeHarness:
    def __init__(self) -> None:
        self.geocoder = FakeGeocoder()
        self.geocoder.add(*KENCOM, "Kencom Stage", "stage")
        self.geocoder.nothing_at(*OCEAN)

    def arrange(self, scenario: str) -> None:
        if scenario == "reverse_temporary":
            self.geocoder.fail_next("temporary")
        elif scenario == "reverse_permanent":
            self.geocoder.fail_next("permanent")
        elif scenario == "reverse_lost":
            self.geocoder.fail_next("temporary")
        elif scenario == "healthcheck_unhealthy":
            self.geocoder.healthy = False
        elif scenario == "healthcheck_ok":
            self.geocoder.healthy = True
        elif scenario == "reverse_hostile":
            self.geocoder.add(*KENCOM, HOSTILE_NAME, "stage")

    def finish(self) -> None:
        pass


class TestFakeGeocoder(GeocoderContract):
    @pytest.fixture
    def harness(self) -> FakeHarness:
        return FakeHarness()


async def test_fake_grid_names_are_deterministic_and_stable_across_nearby_points():
    g = FakeGeocoder(grid_degrees=0.01)
    a = await g.reverse(-1.2863, 36.8172)
    b = await g.reverse(-1.2869, 36.8179)
    c = await g.reverse(-1.3000, 36.8172)
    assert a == b and a.kind == "area" and a.source == "fake"
    assert a != c and a.name.startswith("Grid ") and len(g.calls) == 3


async def test_fake_failure_queue_then_normal():
    g = FakeGeocoder()
    g.fail_next("temporary", times=2)
    for _ in range(2):
        with pytest.raises(GeocoderTemporary):
            await g.reverse(*KENCOM)
    assert (await g.reverse(*KENCOM)).found
