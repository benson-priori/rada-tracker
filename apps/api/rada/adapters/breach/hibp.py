import time

import httpx

from rada.adapters import http
from rada.adapters.breach.port import ERRORS, BreachCheckPermanent, sha1_prefix_suffix, validate_password
from rada.adapters.errors import HealthResult

BASE_URL = "https://api.pwnedpasswords.com"
ALLOW = frozenset({"api.pwnedpasswords.com"})
RANGE_PATH = "/range/"
HEALTH_PREFIX = "5BAA6"
USER_AGENT = "rada/0.1 (ops@priori.co.ke)"


def parse_range(body: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in body.splitlines():
        suffix, _, count = line.strip().partition(":")
        if suffix and count.strip().isdigit():
            counts[suffix.upper()] = int(count)
    return counts


class HibpBreachedPasswordChecker:
    name = "hibp"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.client = http.client(
            BASE_URL, ALLOW, headers={"User-Agent": USER_AGENT, "Add-Padding": "true"}, transport=transport
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def _range(self, prefix: str) -> dict[str, int]:
        response = await http.request(self.client, "GET", RANGE_PATH + prefix, errors=ERRORS)
        counts = parse_range(response.text)
        if not counts:
            raise BreachCheckPermanent("bad_range_response", "range response had no hash lines")
        return counts

    async def breach_count(self, password: str) -> int:
        prefix, suffix = sha1_prefix_suffix(validate_password(password))
        return (await self._range(prefix)).get(suffix, 0)

    async def is_breached(self, password: str) -> bool:
        return await self.breach_count(password) > 0

    async def healthcheck(self) -> HealthResult:
        started = time.monotonic()
        try:
            counts = await self._range(HEALTH_PREFIX)
        except (http.Temporary, http.Permanent, http.Indeterminate) as e:
            return HealthResult(
                False, self.name, f"{getattr(e, 'code', 'error')}: {e}", int((time.monotonic() - started) * 1000)
            )
        return HealthResult(
            True, self.name, f"{len(counts)} suffixes in the probe range", int((time.monotonic() - started) * 1000)
        )
