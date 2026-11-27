import json
from typing import Any


def kinds_from(raw: Any, primary: str | None = None) -> tuple[str, ...]:
    """The kinds a user holds, from the `roles` array the identity procedures return: a list of kinds, or of objects
    carrying a `kind`. The legacy scalar `primary` is always included, first when nothing else orders them. Anything
    unreadable yields no extra kinds, never more."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    kinds: list[str] = [primary] if primary else []
    for item in raw if isinstance(raw, (list, tuple)) else ():
        kind = item.get("kind") if isinstance(item, dict) else item
        if isinstance(kind, str) and kind and kind not in kinds:
            kinds.append(kind)
    return tuple(kinds)
