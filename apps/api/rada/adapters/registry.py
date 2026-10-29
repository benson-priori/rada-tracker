from collections.abc import Callable
from typing import TYPE_CHECKING, TypeVar

from rada.adapters.errors import AdapterConfigError

if TYPE_CHECKING:
    from rada.core.settings import Settings

T = TypeVar("T")


class Registry[T]:
    def __init__(self, port: str, setting: str):
        self.port = port
        self.setting = setting
        self._factories: dict[str, Callable[[Settings], T]] = {}

    def add(self, name: str, factory: Callable[["Settings"], T]) -> None:
        if name in self._factories:
            raise ValueError(f"{self.port} adapter {name!r} registered twice")
        self._factories[name] = factory

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._factories))

    def build(self, name: str, settings: "Settings") -> T:
        factory = self._factories.get(name)
        if factory is None:
            raise AdapterConfigError(
                "unknown_adapter",
                f"{self.setting}={name!r} is not a known {self.port} adapter; valid names: {', '.join(self.names())}",
                detail={"setting": self.setting, "valid": list(self.names())},
            )
        return factory(settings)
