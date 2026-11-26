from rada.adapters.errors import HealthResult
from rada.adapters.objects.port import ObjectStoreUnavailable, checked_key, checked_prefix


class MemoryObjectStore:
    """Objects in a dict, for tests and a local run; `down` makes every call fail as the disk store does."""

    name = "objects-memory"

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.down = False

    def _up(self) -> None:
        if self.down:
            raise ObjectStoreUnavailable("the photo store did not answer; try again")

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        checked_key(key)
        self._up()
        self.objects[key] = (data, content_type)

    async def get(self, key: str) -> bytes | None:
        checked_key(key)
        self._up()
        found = self.objects.get(key)
        return found[0] if found else None

    async def delete(self, key: str) -> None:
        checked_key(key)
        self._up()
        self.objects.pop(key, None)

    async def keys(self, prefix: str) -> list[str]:
        checked_prefix(prefix)
        self._up()
        return sorted(k for k in self.objects if k.startswith(prefix) and "/" not in k[len(prefix) :])

    async def healthcheck(self) -> HealthResult:
        return HealthResult(not self.down, self.name, "forced down" if self.down else "", 0)
