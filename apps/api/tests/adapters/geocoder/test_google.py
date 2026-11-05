import traceback
from pathlib import Path

import pytest

from rada.adapters.errors import AdapterConfigError
from rada.adapters.geocoder import google as gg, select
from rada.adapters.geocoder.google import GoogleGeocoder
from rada.adapters.geocoder.port import GeocoderError, GeocoderTemporary
from rada.core.settings import Settings
from tests.adapters.geocoder.contract import KENCOM, GeocoderContract
from tests.adapters.replay import ReplayTransport

CASSETTES = Path(__file__).parent / "cassettes" / "google"
KEY = "not-a-real-google-key"


class GoogleHarness:
    def __init__(self) -> None:
        self.transport = ReplayTransport()
        self.geocoder = GoogleGeocoder(KEY, transport=self.transport)

    def arrange(self, scenario: str) -> None:
        if scenario != "none":
            self.transport.load(CASSETTES / f"{scenario}.json")

    def finish(self) -> None:
        assert self.transport.exhausted(), f"cassette not fully consumed: {len(self.transport.queue)} left"


class TestGoogleReplay(GeocoderContract):
    @pytest.fixture
    def harness(self) -> GoogleHarness:
        return GoogleHarness()


def test_cassettes_are_labelled_with_provenance():
    for path in CASSETTES.glob("*.json"):
        t = ReplayTransport()
        t.load(path)
        assert t.meta["source"] in ("handwritten-from-docs", "live"), path.name


@pytest.mark.parametrize(
    "types, expected",
    [
        (["bus_station", "transit_station", "point_of_interest", "establishment"], "stage"),
        (["route"], "road"),
        (["sublocality_level_1", "sublocality", "political"], "suburb"),
        (["neighborhood", "political"], "suburb"),
        (["locality", "political"], "town"),
        (["establishment", "point_of_interest"], "poi"),
        (["gas_station", "point_of_interest", "establishment"], "fuel"),
        (["car_wash", "point_of_interest", "establishment"], "car_wash"),
        (["car_repair", "point_of_interest", "establishment"], "garage"),
        (["administrative_area_level_2", "political"], "area"),
        (["plus_code"], "unknown"),
    ],
)
def test_google_types_map_to_the_closed_vocabulary(types, expected):
    assert gg.classify(types) == expected


def test_a_service_place_is_named_by_its_own_address_line_not_the_street_number_beside_it():
    """Reverse geocoding lists a landmark's components street number first, so reading them in order would call a
    petrol station "87". The filter Google accepts is address types only, so a station arrives as a
    point_of_interest whose own `types` still say gas_station."""
    result = {
        "types": ["gas_station", "point_of_interest", "establishment"],
        "address_components": [
            {"long_name": "87", "short_name": "87", "types": ["street_number"]},
            {"long_name": "Waiyaki Way", "short_name": "Waiyaki Way", "types": ["route"]},
        ],
        "formatted_address": "Shell Westlands, Waiyaki Way, Nairobi, Kenya",
    }
    kind = gg.classify(result["types"])

    assert kind == "fuel"
    assert gg.pick_name(result, kind) == "Shell Westlands"


def test_the_result_type_filter_stays_within_the_geocoding_address_types():
    """A value the Geocoding API does not know comes back INVALID_REQUEST, which this adapter treats as permanent,
    so every reverse geocode would fail. The Places API types (gas_station and the rest) are read from a result's
    own `types` instead, never sent as a filter."""
    assert not {"gas_station", "car_wash", "car_repair"} & set(gg.RESULT_TYPES.split("|"))


async def test_the_key_travels_only_in_the_query_to_the_allowlisted_host_and_results_are_normalised():
    t = ReplayTransport()
    t.load(CASSETTES / "reverse_ok.json")
    g = GoogleGeocoder(KEY, transport=t)
    place = await g.reverse(*KENCOM)
    assert place.name == "Kencom Bus Station" and place.kind == "stage" and place.source == "google"
    req = t.played[0]
    assert req.url.host == "maps.googleapis.com" and req.url.params["key"] == KEY and "key" not in str(req.headers)
    assert t.exhausted()


async def test_over_query_limit_is_temporary_with_a_retry_hint():
    t = ReplayTransport()
    t.load(CASSETTES / "reverse_temporary.json")
    g = GoogleGeocoder(KEY, transport=t)
    with pytest.raises(GeocoderTemporary) as e:
        await g.reverse(*KENCOM)
    assert e.value.code == "provider_throttled" and e.value.retry_after == 60.0


@pytest.mark.parametrize("scenario", ["reverse_lost", "reverse_temporary", "reverse_permanent"])
async def test_the_api_key_never_reaches_a_rendered_traceback(scenario):
    """The key rides in the query string because this provider requires it, so the URL is a secret."""
    t = ReplayTransport()
    t.load(CASSETTES / f"{scenario}.json")
    g = GoogleGeocoder(KEY, transport=t)
    with pytest.raises(GeocoderError) as excinfo:
        await g.reverse(*KENCOM)
    rendered = "".join(traceback.format_exception(excinfo.value))
    assert KEY not in rendered, "the key reached a traceback, which Sentry would ship"
    assert "key=" not in rendered and "maps.googleapis.com/maps/api/geocode/json?" not in rendered
    assert KEY not in str(excinfo.value) and KEY not in repr(excinfo.value)
    assert KEY not in str(excinfo.value.detail)


async def test_suppressing_the_cause_keeps_the_diagnosis_we_act_on():
    t = ReplayTransport()
    t.load(CASSETTES / "reverse_lost.json")
    with pytest.raises(GeocoderTemporary) as excinfo:
        await GoogleGeocoder(KEY, transport=t).reverse(*KENCOM)
    assert excinfo.value.code == "response_lost", "the stable code survives"
    assert "ReadTimeout" in str(excinfo.value), "the underlying failure type survives"
    assert excinfo.value.__cause__ is None and excinfo.value.__suppress_context__


def test_missing_key_is_a_config_error_and_select_requires_it():
    with pytest.raises(AdapterConfigError):
        GoogleGeocoder("", transport=ReplayTransport())
    with pytest.raises(AdapterConfigError) as e:
        select(Settings(geocoder="google", _env_file=None))
    assert e.value.code == "missing_setting"
    g = select(Settings(geocoder="google", google_geocoding_api_key=KEY, _env_file=None))
    assert g.name == "google"
