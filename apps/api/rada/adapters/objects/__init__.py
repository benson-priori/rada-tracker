from typing import TYPE_CHECKING

from rada.adapters.objects.disk import DiskObjectStore
from rada.adapters.objects.memory import MemoryObjectStore
from rada.adapters.objects.port import ObjectStore, ObjectStoreUnavailable, checked_key, checked_prefix
from rada.adapters.registry import Registry

if TYPE_CHECKING:
    from rada.core.settings import Settings

__all__ = [
    "DiskObjectStore",
    "MemoryObjectStore",
    "ObjectStore",
    "ObjectStoreUnavailable",
    "checked_key",
    "checked_prefix",
    "registry",
    "select",
]

registry: Registry[ObjectStore] = Registry("objects", "RADA_OBJECT_STORE")
registry.add("disk", lambda s: DiskObjectStore(s.object_dir, s.object_timeout_seconds))
registry.add("memory", lambda s: MemoryObjectStore())


def select(settings: "Settings") -> ObjectStore:
    return registry.build(settings.object_store, settings)
