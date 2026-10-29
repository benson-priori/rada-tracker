import dataclasses
import math
import unicodedata
from typing import Protocol

import pytest

from rada.adapters.errors import Indeterminate, Permanent, Temporary
from rada.adapters.geocoder.port import (
    MAX_NAME,
    PLACE_KINDS,
    Geocoder,
    GeocoderError,
    GeocoderIndeterminate,
    GeocoderPermanent,
    GeocoderTemporary,
    Place,
)

KENCOM = (-1.286389, 36.817223)
OCEAN = (-3.0, 45.0)


class GeocoderHarness(Protocol):
    geocoder: Geocoder

    def arrange(self, scenario: str) -> None: ...

    def finish(self) -> None: ...


class GeocoderContract:
    @pytest.fixture(autouse=True)
    def _finish(self, harness: GeocoderHarness):
        yield
        harness.finish()

    async def test_reverse_returns_a_named_place_from_the_closed_kind_vocabulary(self, harness: GeocoderHarness):
        harness.arrange("reverse_ok")
        place = await harness.geocoder.reverse(*KENCOM)
        assert isinstance(place, Place) and place.found
        assert place.kind in PLACE_KINDS and place.source == harness.geocoder.name

    async def test_reverse_with_nothing_there_returns_an_empty_place_not_an_error(self, harness: GeocoderHarness):
        harness.arrange("reverse_none")
        place = await harness.geocoder.reverse(*OCEAN)
        assert (
            isinstance(place, Place)
            and not place.found
            and place.kind == "unknown"
            and place.source == harness.geocoder.name
        )

    @pytest.mark.parametrize(
        "lat, lon",
        [
            (91.0, 0.0),
            (-91.0, 0.0),
            (0.0, 181.0),
            (0.0, -180.5),
            (math.nan, 0.0),
            (0.0, math.inf),
            ("1.0", 2.0),
            (True, 1.0),
            (None, 1.0),
        ],
    )
    async def test_invalid_coordinates_are_rejected_before_the_provider(self, harness: GeocoderHarness, lat, lon):
        harness.arrange("none")
        with pytest.raises(GeocoderPermanent) as e:
            await harness.geocoder.reverse(lat, lon)
        assert e.value.code == "invalid_coordinates"

    async def test_temporary_provider_failure_is_temporary(self, harness: GeocoderHarness):
        harness.arrange("reverse_temporary")
        with pytest.raises(GeocoderTemporary) as e:
            await harness.geocoder.reverse(*KENCOM)
        assert isinstance(e.value, (GeocoderError, Temporary))

    async def test_permanent_provider_rejection_is_permanent(self, harness: GeocoderHarness):
        harness.arrange("reverse_permanent")
        with pytest.raises(GeocoderPermanent) as e:
            await harness.geocoder.reverse(*KENCOM)
        assert isinstance(e.value, (GeocoderError, Permanent))

    async def test_lost_response_is_temporary_because_reverse_geocoding_has_no_side_effect(
        self, harness: GeocoderHarness
    ):
        harness.arrange("reverse_lost")
        with pytest.raises(GeocoderTemporary) as e:
            await harness.geocoder.reverse(*KENCOM)
        assert not isinstance(e.value, Indeterminate)

    async def test_healthcheck_reports_healthy_and_unhealthy_without_raising(self, harness: GeocoderHarness):
        harness.arrange("healthcheck_ok")
        ok = await harness.geocoder.healthcheck()
        assert ok.ok is True and ok.adapter == harness.geocoder.name
        harness.arrange("healthcheck_unhealthy")
        bad = await harness.geocoder.healthcheck()
        assert bad.ok is False and bad.detail

    async def test_a_hostile_provider_name_cannot_forge_lines_or_inflate_an_sms(self, harness: GeocoderHarness):
        """Place names are crowd-edited map data that end up in an SMS the owner trusts and we pay for."""
        harness.arrange("reverse_hostile")
        place = await harness.geocoder.reverse(*KENCOM)
        assert place.found, "a hostile name should be cleaned, not dropped"
        assert len(place.name) <= MAX_NAME
        assert not any(ch in place.name for ch in "\n\r\t\v\f")
        assert all(unicodedata.category(ch) not in ("Cc", "Cf") for ch in place.name)
        assert "  " not in place.name and place.name == place.name.strip()
        assert place.kind in PLACE_KINDS

    def test_results_expose_only_port_fields(self, harness: GeocoderHarness):
        harness.arrange("none")
        assert {f.name for f in dataclasses.fields(Place)} == {"name", "kind", "source"}
        assert GeocoderIndeterminate.code == "geocoder_indeterminate"
