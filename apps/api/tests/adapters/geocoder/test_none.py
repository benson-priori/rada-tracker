import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.geocoder import FakeGeocoder, registry, select
from rada.adapters.geocoder.none import NoGeocoder
from rada.adapters.geocoder.port import nothing
from rada.core.settings import Settings
from tests.adapters.geocoder.contract import KENCOM, OCEAN, GeocoderContract

NO_PROVIDER = {
    "reverse_ok",
    "reverse_temporary",
    "reverse_permanent",
    "reverse_lost",
    "reverse_hostile",
    "healthcheck_unhealthy",
}


class NoneHarness:
    def __init__(self) -> None:
        self.geocoder = NoGeocoder()

    def arrange(self, scenario: str) -> None:
        if scenario in NO_PROVIDER:
            pytest.skip(f"{scenario}: the none adapter has no provider to answer or fail")

    def finish(self) -> None:
        pass


class TestNoGeocoder(GeocoderContract):
    @pytest.fixture
    def harness(self) -> NoneHarness:
        return NoneHarness()


@pytest.mark.parametrize("point", [KENCOM, OCEAN, (0.0, 0.0), (-90.0, 180.0)])
async def test_none_never_names_a_place_even_where_another_adapter_would(point):
    assert await NoGeocoder().reverse(*point) == nothing("none")


async def test_none_is_healthy_with_no_provider_to_reach():
    result = await NoGeocoder().healthcheck()
    assert result.ok and result.adapter == "none" and not result.detail


async def test_select_none_comes_back_bare_so_nothing_is_limited_retried_or_cached():
    g = select(Settings(geocoder="none", geocoder_rate_per_second=0.001, _env_file=None))
    assert type(g) is NoGeocoder and g.name == "none" and "none" in registry.names()
    for _ in range(5):
        assert not (await g.reverse(*KENCOM)).found


def test_select_refuses_the_fake_geocoder_in_production_where_none_is_the_safe_value():
    """A host missing its RADA_GEOCODER line falls back to the default `fake`, whose invented names owners would
    take as real."""
    for spelling in ("production", "Production", " PRODUCTION "):
        with pytest.raises(AdapterConfigError) as e:
            select(Settings(environment=spelling, geocoder="fake", _env_file=None))
        assert e.value.code == "fake_geocoder_in_production" and "RADA_GEOCODER=none" in str(e.value)
    assert type(select(Settings(environment="production", geocoder="none", _env_file=None))) is NoGeocoder
    assert isinstance(select(Settings(environment="dev", _env_file=None)).inner.inner.inner, FakeGeocoder)
