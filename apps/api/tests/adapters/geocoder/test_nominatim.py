from pathlib import Path

import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.geocoder import nominatim as nm, select
from rada.adapters.geocoder.decorators import CachedGeocoder, RateLimitedGeocoder, RetryingGeocoder
from rada.adapters.geocoder.nominatim import NominatimGeocoder
from rada.adapters.geocoder.port import GeocoderPermanent
from rada.core.settings import Settings
from tests.adapters.geocoder.contract import KENCOM, GeocoderContract
from tests.adapters.replay import ReplayTransport

CASSETTES = Path(__file__).parent / "cassettes" / "nominatim"
BASE = "http://127.0.0.1:8080"


class NominatimHarness:
    def __init__(self) -> None:
        self.transport = ReplayTransport()
        self.geocoder = NominatimGeocoder(BASE, transport=self.transport)

    def arrange(self, scenario: str) -> None:
        if scenario != "none":
            self.transport.load(CASSETTES / f"{scenario}.json")

    def finish(self) -> None:
        assert self.transport.exhausted(), f"cassette not fully consumed: {len(self.transport.queue)} left"


class TestNominatimReplay(GeocoderContract):
    @pytest.fixture
    def harness(self) -> NominatimHarness:
        return NominatimHarness()


def test_cassettes_are_labelled_with_provenance():
    for path in CASSETTES.glob("*.json"):
        t = ReplayTransport()
        t.load(path)
        assert t.meta["source"] in ("handwritten-from-docs", "self-hosted", "public"), path.name


@pytest.mark.parametrize(
    "category, kind, expected",
    [
        ("highway", "bus_stop", "stage"),
        ("amenity", "bus_station", "stage"),
        ("public_transport", "platform", "stage"),
        ("highway", "primary", "road"),
        ("highway", "residential", "road"),
        ("place", "suburb", "suburb"),
        ("place", "neighbourhood", "suburb"),
        ("place", "town", "town"),
        ("place", "city", "town"),
        ("place", "island", "area"),
        ("amenity", "fuel", "fuel"),
        ("amenity", "car_wash", "car_wash"),
        ("shop", "car_repair", "garage"),
        ("amenity", "restaurant", "poi"),
        ("shop", "supermarket", "poi"),
        ("shop", "supermarket", "poi"),
        ("boundary", "administrative", "area"),
        ("fnord", "thing", "unknown"),
    ],
)
def test_osm_categories_map_to_the_closed_vocabulary(category, kind, expected):
    assert nm.classify(category, kind) == expected


def test_a_poi_with_no_name_of_its_own_is_no_landmark_and_an_unnamed_service_place_keeps_its_kind():
    unnamed = {"category": "amenity", "type": "parking", "address": {"road": "TRM Drive"}}
    assert nm.place_kind(unnamed) == "area" and nm.pick_name(unnamed) == "TRM Drive"
    assert nm.place_kind({**unnamed, "name": "Mpaka House Parking"}) == "poi"
    assert nm.place_kind({"category": "amenity", "type": "fuel"}) == "fuel"
    assert nm.place_kind({"category": "highway", "type": "bus_stop"}) == "stage"


def test_name_falls_back_through_address_then_display_name():
    assert nm.pick_name({"name": "Kencom Stage"}) == "Kencom Stage"
    assert nm.pick_name({"name": "", "address": {"road": "Moi Avenue", "city": "Nairobi"}}) == "Moi Avenue"
    assert nm.pick_name({"address": {"suburb": "Westlands"}}) == "Westlands"
    assert nm.pick_name({"display_name": "Somewhere, Nairobi, Kenya"}) == "Somewhere"
    assert nm.pick_name({}) == ""


async def test_reverse_sends_fixed_params_and_a_user_agent():
    t = ReplayTransport()
    t.load(CASSETTES / "reverse_ok.json")
    g = NominatimGeocoder(BASE, transport=t)
    place = await g.reverse(*KENCOM)
    assert place.name == "Kencom Bus Station" and place.kind == "stage"
    req = t.played[0]
    assert req.headers["user-agent"].startswith("rada/") and req.url.params["format"] == "jsonv2"
    assert req.url.params["zoom"] == "18" and req.url.params["addressdetails"] == "1"
    assert t.exhausted()


async def test_unknown_osm_kind_is_counted_not_raised():
    t = ReplayTransport()
    t.load(CASSETTES / "reverse_unknown_kind.json")
    g = NominatimGeocoder(BASE, transport=t)
    place = await g.reverse(*KENCOM)
    assert place.kind == "unknown" and place.found and g.unknown_kinds == 1


@pytest.mark.parametrize(
    "url", ["http://10.0.0.5:8080", "http://nominatim.internal:8080", "https://169.254.169.254/", "ftp://127.0.0.1/"]
)
def test_base_url_must_be_loopback_http_or_https_hostname(url):
    with pytest.raises(AdapterConfigError):
        NominatimGeocoder(url, transport=ReplayTransport())


def test_https_hostname_is_allowed_and_becomes_the_allowlist():
    g = NominatimGeocoder("https://nominatim.rada.priori.co.ke", transport=ReplayTransport())
    assert g.client.base_url.host == "nominatim.rada.priori.co.ke"


async def test_a_404_is_a_misrouted_provider_not_a_place_without_a_name():
    """Nominatim says "no name here" with 200 and `error`; a 404 means a wrong URL, which must not be cached."""
    t = ReplayTransport()
    t.feed([{"request": {"method": "GET", "url": f"{BASE}/reverse"}, "response": {"status": 404, "text": "nope"}}])
    with pytest.raises(GeocoderPermanent) as e:
        await NominatimGeocoder(BASE, transport=t).reverse(*KENCOM)
    assert e.value.code == "http_404"


def test_select_composes_cache_outside_retry_outside_rate_limit_so_each_attempt_takes_a_token():
    g = select(Settings(geocoder="nominatim", nominatim_url=BASE, _env_file=None))
    assert (
        isinstance(g, CachedGeocoder)
        and isinstance(g.inner, RetryingGeocoder)
        and isinstance(g.inner.inner, RateLimitedGeocoder)
    )
    assert isinstance(g.inner.inner.inner, NominatimGeocoder) and g.name == "nominatim"
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(geocoder="here", _env_file=None))
    assert "fake, google, nominatim, none" in str(e.value)
    with pytest.raises(AdapterConfigError):
        select(Settings(geocoder="nominatim", nominatim_url="http://10.0.0.5:8080", _env_file=None))
