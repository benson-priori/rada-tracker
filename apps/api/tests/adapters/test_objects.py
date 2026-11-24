"""The object store adapters: a key is a server-made path and nothing else, a disk write is whole or absent, a read
of nothing is None, a delete is idempotent, a listing shows only the finished objects of one folder, a slow or
failing disk is a retryable 503 within the timeout, and the registry builds what `RADA_OBJECT_STORE` names."""

import asyncio
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rada.adapters import objects
from rada.adapters.errors import AdapterConfigError
from rada.adapters.objects import (
    DiskObjectStore,
    MemoryObjectStore,
    ObjectStoreUnavailable,
    checked_key,
    checked_prefix,
    disk as disk_module,
)
from tests.identity.conftest import settings_for_tests

FOLDER = "install/0b6f7a52-3f5e-4c43-9d55-5a2b8e0f7c11/"
GOOD = FOLDER + "before-" + "a" * 64 + ".jpg"
AFTER = FOLDER + "after-" + "b" * 64 + ".png"


@pytest.mark.parametrize(
    "key",
    [
        "../escape.jpg",
        "install/../../etc/passwd",
        "/etc/passwd",
        "C:/windows/x.jpg",
        "install//x.jpg",
        "install/x.jpg/",
        "Install/x.jpg",
        "install/x..jpg",
        "install/.hidden",
        "install\\x.jpg",
        "install/x.jpg\x00",
        "",
        "a" * 201,
    ],
)
def test_a_key_that_is_not_a_server_made_path_is_refused(key, tmp_path):
    with pytest.raises(ValueError):
        checked_key(key)
    with pytest.raises(ValueError):
        DiskObjectStore(tmp_path).path(key)


async def test_a_disk_write_lands_whole_under_the_root_and_a_repeat_replaces_it(tmp_path):
    store = DiskObjectStore(tmp_path / "objects")
    await store.put(GOOD, b"\xff\xd8\xffone", "image/jpeg")
    await store.put(GOOD, b"\xff\xd8\xfftwo", "image/jpeg")
    target = tmp_path / "objects" / GOOD
    assert target.read_bytes() == b"\xff\xd8\xfftwo"
    assert [p.name for p in target.parent.iterdir()] == [target.name], "no temporary file is left behind"
    if sys.platform != "win32":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
        assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700


async def test_a_failing_disk_is_a_retryable_503_and_leaves_no_partial_file(tmp_path, monkeypatch):
    store = DiskObjectStore(tmp_path)

    def disk_full(fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(disk_module.os, "fsync", disk_full)
    with pytest.raises(ObjectStoreUnavailable) as down:
        await store.put(GOOD, b"\xff\xd8\xffdata", "image/jpeg")
    assert (down.value.http_status, down.value.code, down.value.retryable) == (503, "object_store_unavailable", True)
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]


async def test_a_disk_slower_than_the_timeout_is_a_503_in_bounded_time(tmp_path, monkeypatch):
    store = DiskObjectStore(tmp_path, timeout_seconds=0.05)

    async def stalled(func, *args):
        await asyncio.sleep(5)

    monkeypatch.setattr(disk_module.asyncio, "to_thread", stalled)
    started = asyncio.get_running_loop().time()
    with pytest.raises(ObjectStoreUnavailable):
        await store.put(GOOD, b"\xff\xd8\xffdata", "image/jpeg")
    assert asyncio.get_running_loop().time() - started < 1


async def test_the_memory_store_keeps_what_it_was_given_and_can_be_down():
    store = MemoryObjectStore()
    await store.put(GOOD, b"x", "image/png")
    assert store.objects == {GOOD: (b"x", "image/png")}
    store.down = True
    with pytest.raises(ObjectStoreUnavailable):
        await store.put(GOOD, b"y", "image/png")
    with pytest.raises(ValueError):
        await MemoryObjectStore().put("../x", b"y", "image/png")


def test_the_registry_builds_the_named_store_and_names_the_valid_ones(tmp_path):
    s = settings_for_tests().model_copy(update={"object_dir": tmp_path, "object_timeout_seconds": 3.0})
    built = objects.select(s)
    assert isinstance(built, DiskObjectStore) and (built.root, built.timeout_seconds) == (tmp_path, 3.0)
    assert isinstance(objects.select(s.model_copy(update={"object_store": "memory"})), MemoryObjectStore)
    with pytest.raises(AdapterConfigError) as unknown:
        objects.select(s.model_copy(update={"object_store": "s3"}))
    assert unknown.value.detail["valid"] == ["disk", "memory"]


def test_the_default_store_is_the_api_units_state_directory():
    s = settings_for_tests()
    assert (s.object_store, s.object_dir) == ("disk", Path("/var/lib/rada/objects"))
    unit = (Path(__file__).resolve().parents[4] / "deploy" / "systemd" / "rada-api.service").read_text("utf-8")
    assert "StateDirectory=rada/objects" in unit.splitlines()


@pytest.mark.parametrize(
    "prefix", ["install", "install//", "../install/", "/install/", "Install/", "", "install/x.jpg"]
)
def test_a_prefix_is_a_key_folder_with_its_slash(prefix):
    with pytest.raises(ValueError):
        checked_prefix(prefix)
    assert checked_prefix(FOLDER) == FOLDER


async def test_the_disk_reads_deletes_and_lists_only_finished_objects_of_one_folder(tmp_path):
    store = DiskObjectStore(tmp_path)
    assert await store.keys(FOLDER) == [], "a folder never written is empty, not an error"
    assert await store.get(GOOD) is None
    await store.put(GOOD, bytes([0xFF, 0xD8, 0xFF]) + b"one", "image/jpeg")
    await store.put(AFTER, bytes([0x89]) + b"PNGtwo", "image/png")
    await store.put(FOLDER + "nested/x.jpg", b"deeper", "image/jpeg")
    await store.put("install/another/before.jpg", b"other job", "image/jpeg")
    (tmp_path / FOLDER / ".before.jpg.0123456789abcdef.part").write_bytes(b"half a write")
    assert await store.get(GOOD) == bytes([0xFF, 0xD8, 0xFF]) + b"one"
    assert await store.keys(FOLDER) == [AFTER, GOOD]

    await store.delete(GOOD)
    await store.delete(GOOD)
    assert await store.get(GOOD) is None
    assert await store.keys(FOLDER) == [AFTER]
    with pytest.raises(ValueError):
        await store.delete("../escape.jpg")
    with pytest.raises(ValueError):
        await store.keys("../")


async def test_a_failing_delete_or_listing_is_a_retryable_503(tmp_path, monkeypatch):
    store = DiskObjectStore(tmp_path)
    await store.put(GOOD, b"x", "image/jpeg")

    def refused(*args):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(disk_module, "_delete", refused)
    monkeypatch.setattr(disk_module, "_names", refused)
    monkeypatch.setattr(disk_module, "_read", refused)
    for call in (store.delete(GOOD), store.keys(FOLDER), store.get(GOOD)):
        with pytest.raises(ObjectStoreUnavailable):
            await call
    assert (tmp_path / GOOD).exists()


async def test_the_memory_store_reads_deletes_and_lists_one_folder():
    store = MemoryObjectStore()
    await store.put(GOOD, b"one", "image/jpeg")
    await store.put(AFTER, b"two", "image/png")
    await store.put(FOLDER + "nested/x.jpg", b"deeper", "image/jpeg")
    assert (await store.get(GOOD), await store.get(FOLDER + "gone.jpg")) == (b"one", None)
    assert await store.keys(FOLDER) == [AFTER, GOOD]
    await store.delete(GOOD)
    await store.delete(GOOD)
    assert await store.keys(FOLDER) == [AFTER]
    store.down = True
    for call in (store.get(AFTER), store.delete(AFTER), store.keys(FOLDER)):
        with pytest.raises(ObjectStoreUnavailable):
            await call


def private_root(tmp_path: Path) -> Path:
    root = tmp_path / "objects"
    root.mkdir(mode=0o700)
    root.chmod(0o700)
    return root


async def test_a_healthy_disk_passes_its_check_and_keeps_nothing(tmp_path):
    root = private_root(tmp_path)
    result = await DiskObjectStore(root).healthcheck()
    assert (result.ok, result.adapter, result.detail) == (True, "objects-disk", "")
    assert result.latency_ms is not None and result.latency_ms >= 0
    assert not list(root.iterdir())


async def test_a_missing_root_fails_the_check_and_is_not_created(tmp_path):
    """The operator runs the check as root, so a root it made would be root's and lock the API out."""
    missing = tmp_path / "objects"
    result = await DiskObjectStore(missing).healthcheck()
    assert not result.ok and "missing" in result.detail and "rada-api.service" in result.detail
    assert not missing.exists()


async def test_a_root_that_is_a_file_fails_the_check(tmp_path):
    root = tmp_path / "objects"
    root.write_bytes(b"")
    result = await DiskObjectStore(root).healthcheck()
    assert not result.ok and "not a directory" in result.detail


async def test_a_failing_probe_fails_the_check_naming_the_error_and_leaves_nothing(tmp_path, monkeypatch):
    root = private_root(tmp_path)

    def disk_full(fd):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(disk_module.os, "fsync", disk_full)
    result = await DiskObjectStore(root).healthcheck()
    assert (result.ok, result.detail) == (False, "probe failed: OSError")
    assert not list(root.iterdir())


async def test_a_disk_slower_than_the_timeout_fails_the_check_in_bounded_time(tmp_path, monkeypatch):
    store = DiskObjectStore(private_root(tmp_path), timeout_seconds=0.05)

    async def stalled(func, *args):
        await asyncio.sleep(5)

    monkeypatch.setattr(disk_module.asyncio, "to_thread", stalled)
    started = asyncio.get_running_loop().time()
    result = await store.healthcheck()
    assert (result.ok, result.detail) == (False, "probe failed: TimeoutError")
    assert asyncio.get_running_loop().time() - started < 1


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX ownership and modes")
async def test_a_root_other_users_can_open_fails_the_check(tmp_path):
    root = private_root(tmp_path)
    root.chmod(0o750)
    result = await DiskObjectStore(root).healthcheck()
    assert not result.ok and "open to other users" in result.detail and "750" in result.detail
    assert not list(root.iterdir())


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX ownership and modes")
def test_a_root_owned_by_root_fails_the_check():
    class RootOwned:
        def stat(self):
            return SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=0)

        def __str__(self):
            return "/var/lib/rada/objects"

    assert (
        disk_module._root_problem(RootOwned())
        == "/var/lib/rada/objects is owned by root, so the API user cannot write it"
    )


async def test_the_memory_store_check_follows_its_down_switch():
    store = MemoryObjectStore()
    assert (await store.healthcheck()).ok
    store.down = True
    result = await store.healthcheck()
    assert (result.ok, result.adapter, result.detail) == (False, "objects-memory", "forced down")


@pytest.mark.parametrize("name", objects.registry.names())
def test_every_registered_store_has_a_healthcheck(name, tmp_path):
    s = settings_for_tests().model_copy(update={"object_dir": tmp_path, "object_store": name})
    assert callable(getattr(objects.select(s), "healthcheck", None))
