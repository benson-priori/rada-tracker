"""Objects as files under one directory on the API's host (`RADA_OBJECT_DIR`, the API unit's state directory). A
write lands in a temporary file beside its target, is flushed to disk and renamed over it, so a reader never sees
half an object and a crash leaves at most a stray temporary file, which is never listed as a key. Files and
directories are the API user's alone. Every call runs off the event loop and is bounded by the timeout."""

import asyncio
import logging
import os
import secrets
import stat
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from rada.adapters.errors import HealthResult
from rada.adapters.objects.port import KEY, ObjectStoreUnavailable, checked_key, checked_prefix

log = logging.getLogger("rada.adapters.objects.disk")
T = TypeVar("T")


class DiskObjectStore:
    name = "objects-disk"

    def __init__(self, root: Path, timeout_seconds: float = 10.0):
        self.root = root
        self.timeout_seconds = timeout_seconds

    def path(self, key: str) -> Path:
        root = self.root.resolve()
        target = (root / checked_key(key)).resolve()
        if not target.is_relative_to(root) or target == root:
            raise ValueError("an object key stays inside the store")
        return target

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await self._bounded("write", _write, self.path(key), data)

    async def get(self, key: str) -> bytes | None:
        return await self._bounded("read", _read, self.path(key))

    async def delete(self, key: str) -> None:
        await self._bounded("delete", _delete, self.path(key))

    async def keys(self, prefix: str) -> list[str]:
        folder = self.path(checked_prefix(prefix)[:-1])
        names = await self._bounded("list", _names, folder)
        return sorted(f"{prefix}{n}" for n in names if KEY.fullmatch(n))

    async def healthcheck(self) -> HealthResult:
        """Proves the root is the API user's own and can be written, and creates nothing: the operator's check runs as
        root, so a root it made would lock the API out. The probe's dotted name is never a key."""
        started = time.perf_counter()
        try:
            problem = await self._bounded("probe", _root_problem, self.root)
            if not problem:
                await self._bounded("probe", _probe, self.root / f".probe-{secrets.token_hex(4)}")
        except ObjectStoreUnavailable as e:
            problem = f"probe failed: {type(e.__cause__ or e).__name__}"
        return HealthResult(not problem, self.name, problem, round((time.perf_counter() - started) * 1000))

    async def _bounded(self, what: str, work: Callable[..., T], *args) -> T:
        try:
            return await asyncio.wait_for(asyncio.to_thread(work, *args), self.timeout_seconds)
        except (OSError, TimeoutError) as e:
            log.warning(
                "object store call failed", extra={"event": f"objects.{what}_failed", "error": type(e).__name__}
            )
            raise ObjectStoreUnavailable("the photo store did not answer; try again") from e


def _write(target: Path, data: bytes) -> None:
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(8)}.part")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _read(target: Path) -> bytes | None:
    try:
        return target.read_bytes()
    except FileNotFoundError:
        return None


def _delete(target: Path) -> None:
    target.unlink(missing_ok=True)


def _names(folder: Path) -> list[str]:
    try:
        return [p.name for p in folder.iterdir() if p.is_file()]
    except FileNotFoundError:
        return []


def _root_problem(root: Path) -> str:
    try:
        info = root.stat()
    except FileNotFoundError:
        return f"{root} missing; rada-api.service creates it on start"
    if not stat.S_ISDIR(info.st_mode):
        return f"{root} is not a directory"
    if os.name == "posix" and info.st_uid == 0:
        return f"{root} is owned by root, so the API user cannot write it"
    if os.name == "posix" and info.st_mode & 0o077:
        return f"{root} is open to other users (mode {stat.S_IMODE(info.st_mode):o})"
    return ""


def _probe(probe: Path) -> None:
    fd = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(b"rada")
            out.flush()
            os.fsync(out.fileno())
    finally:
        probe.unlink(missing_ok=True)
