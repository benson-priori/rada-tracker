import json
from collections.abc import Iterable, Mapping
from dataclasses import fields, is_dataclass
from functools import cache
from types import NoneType, UnionType
from typing import Any, Union, get_args, get_origin, get_type_hints

_JSON_ORIGINS = (dict, list)


@cache
def _layout(cls: type) -> tuple[tuple[str, ...], frozenset[str]]:
    if not is_dataclass(cls):
        raise TypeError(f"{cls.__name__} is not a dataclass")
    hints = get_type_hints(cls)
    names = tuple(f.name for f in fields(cls))
    return names, frozenset(n for n in names if _is_json(hints[n]))


def _is_json(hint: Any) -> bool:
    if get_origin(hint) in (Union, UnionType):
        return any(_is_json(a) for a in get_args(hint) if a is not NoneType)
    return hint in _JSON_ORIGINS or get_origin(hint) in _JSON_ORIGINS


def field_names(cls: type) -> tuple[str, ...]:
    return _layout(cls)[0]


def from_row[T](cls: type[T], row: Mapping[str, Any]) -> T:
    names, json_fields = _layout(cls)
    values = {}
    for name in names:
        value = row[name]
        if name in json_fields and isinstance(value, str):
            value = json.loads(value)
        values[name] = value
    return cls(**values)


def from_row_or_none[T](cls: type[T], row: Mapping[str, Any] | None) -> T | None:
    if row is None or all(v is None for v in row.values()):
        return None
    return from_row(cls, row)


def from_rows[T](cls: type[T], rows: Iterable[Mapping[str, Any]]) -> list[T]:
    return [from_row(cls, r) for r in rows]


def jsonb(values: Any = None, /, **kwargs: Any) -> str:
    if is_dataclass(values) and not isinstance(values, type):
        values = {f.name: getattr(values, f.name) for f in fields(values)}
    merged = {**(values or {}), **kwargs}
    body = {k: _plain(v) for k, v in merged.items() if v is not None}
    return json.dumps(body, separators=(",", ":"), allow_nan=False)


def _plain(v: Any) -> Any:
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, (str, int, float, bool, list, dict)) or v is None:
        return v
    return str(v)
