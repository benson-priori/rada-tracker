"""A place renamed while a trip is open. The engines know a zone by its name, and a saved state names the zones its trip
left, waits in and parked at as they were called then. Read under a set where one has another name, the trip's own
start would look like somewhere else, and coming back to it like an arrival. `renamed` is the state in the names of the
set it is about to be read with."""

from collections.abc import Iterator, Mapping
from typing import Any

from rada.trips.trip import rekeyed
from rada.trips.zones import ZoneSet

ZONE_NAME_KEYS = frozenset({"name", "zone", "start_zone", "end_zone", "via", "members"})
"""Where a state holds a zone's name, alone or in a list. Under `zone` it may also hold the whole zone."""


def renamed(state: dict[str, Any] | None, zones: ZoneSet) -> dict[str, Any] | None:
    """`state` with each zone `zones` has under another name called that. A name the set still has stays, and so does
    one whose place left the set. A state no engine can read is returned as it is, for the engine to refuse."""
    if not state:
        return state
    known = {z.name for z in zones.zones}
    names: dict[str, str] = {}
    for name, lat, lon in _places(state):
        if name not in known and name not in names:
            now = zones.called_now(name, lat, lon)
            if now != name:
                names[name] = now
    return _with_names(state, names) if names else state


def _places(value: Any) -> Iterator[tuple[str, float, float]]:
    """Every zone of a state with its centre: a zone, a visit, and the start of a trip."""
    if isinstance(value, list):
        for v in value:
            yield from _places(v)
    if not isinstance(value, dict):
        return
    centre = [value.get("lat"), value.get("lon")]
    named = ((value.get("name"), centre), (value.get("zone"), centre), (value.get("start_zone"), value.get("origin")))
    for name, at in named:
        if isinstance(name, str) and isinstance(at, list) and len(at) == 2:
            lat, lon = at
            if isinstance(lat, int | float) and isinstance(lon, int | float):
                yield name, lat, lon
    for v in value.values():
        yield from _places(v)


def _with_names(value: Any, names: Mapping[str, str], named: bool = False) -> Any:
    if isinstance(value, str):
        return names.get(value, value) if named else value
    if isinstance(value, list):
        return [_with_names(v, names, named) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: _with_names(v, names, k in ZONE_NAME_KEYS) for k, v in value.items()}
    start, end = out.get("start_zone"), out.get("end_zone")
    if isinstance(out.get("route_key"), str) and (start, end) != (value.get("start_zone"), value.get("end_zone")):
        out["route_key"] = rekeyed(out["route_key"], start, end)
    return out
