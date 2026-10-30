from rada.adapters.errors import HealthResult
from rada.adapters.geocoder.port import Place, nothing, validate_coords


class NoGeocoder:
    """Names no place, so screens fall back to the zone name, then coordinates, and never show an invented name."""

    name = "none"

    async def reverse(self, lat: float, lon: float) -> Place:
        validate_coords(lat, lon)
        return nothing(self.name)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(True, self.name, "", 0)
