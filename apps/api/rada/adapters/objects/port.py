"""Where uploaded files live. The database keeps only an object's key and what proves it (digest, size, type), so
an adapter stores bytes under a key the caller chose and nothing else: no public URL. A key is a server-made path of
lower-case letters, digits, `_`, `-` and `.` segments, so a client value never becomes a path. A prefix is a key's
folder with its trailing `/`, and listing one is how the caller finds the objects no record names."""

import re
from typing import Protocol

from rada.adapters.errors import HealthResult
from rada.core.errors import RadaError

KEY = re.compile(r"[a-z0-9][a-z0-9_-]*(?:\.[a-z0-9]+)?(?:/[a-z0-9][a-z0-9_-]*(?:\.[a-z0-9]+)?)*")
KEY_MAX = 200


class ObjectStoreUnavailable(RadaError):
    """The store could not do what was asked in time; nothing was recorded, so the client may send it again."""

    http_status = 503
    code = "object_store_unavailable"
    retryable = True


def checked_key(key: str) -> str:
    if len(key) > KEY_MAX or not KEY.fullmatch(key):
        raise ValueError("an object key is a server-made path of lower-case segments")
    return key


def checked_prefix(prefix: str) -> str:
    if not prefix.endswith("/"):
        raise ValueError("a prefix is a key's folder and ends with /")
    checked_key(prefix[:-1])
    return prefix


class ObjectStore(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None:
        """Stores `data` under `key`, replacing what was there; a repeat with the same bytes is harmless."""
        ...

    async def get(self, key: str) -> bytes | None:
        """The bytes under `key`, or None when there are none."""
        ...

    async def delete(self, key: str) -> None:
        """Removes the object under `key`; one already gone is not an error, so a repeat is harmless."""
        ...

    async def keys(self, prefix: str) -> list[str]:
        """The keys directly under `prefix`, sorted; a write still in progress is not one."""
        ...

    async def healthcheck(self) -> HealthResult:
        """Whether a write would land now, without storing anything a caller could see."""
        ...
