"""The published SQL surface read straight from `db/`, so wrappers are checked against it without a database.

`RecordingDb` stands in for `rada.core.db.Db`: every call is checked against the procedure's signature (it exists,
the argument count fits its defaults, each argument has a type asyncpg will bind to that parameter) and against
`db/grants.sql` for the role the wrapper runs as. Unscripted calls answer with a row built from the procedure's
declared return shape, so a wrapper reading a column the procedure does not return fails here, not in production.
"""

import inspect
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from pathlib import Path
from types import UnionType
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints
from uuid import UUID, uuid4

from rada.core.records import field_names

DB_DIR = Path(__file__).resolve().parents[1] / "db"

_CREATE_FN = re.compile(r"create\s+or\s+replace\s+function\s+([a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*)\s*\(", re.I)
_CREATE_TYPE = re.compile(r"create\s+type\s+([a-z_]+\.[a-z0-9_]+)\s+as\s*\(", re.I)
_ADD_ATTR = re.compile(
    r"alter\s+type\s+([a-z_]+\.[a-z0-9_]+)\s+add\s+attribute\s+(?:if\s+not\s+exists\s+)?(\"?\w+\"?)\s", re.I
)
_GRANT = re.compile(
    r"grant\s+execute\s+on\s+function\s+([a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*)\s*\(([^)]*)\)\s+to\s+([a-z_,\s]+);", re.I
)


@dataclass(frozen=True)
class Param:
    name: str
    type: str
    default: str | None

    @property
    def has_default(self) -> bool:
        return self.default is not None

    @property
    def null_default(self) -> bool:
        return self.default is not None and re.fullmatch(r"null(::[\w. \[\]]+)?", self.default, re.I) is not None


@dataclass(frozen=True)
class Signature:
    name: str
    params: tuple[Param, ...]
    returns: str

    @property
    def required(self) -> int:
        return sum(1 for p in self.params if not p.has_default)

    @property
    def types(self) -> tuple[str, ...]:
        return tuple(p.type for p in self.params)

    def fits(self, n: int) -> bool:
        return self.required <= n <= len(self.params)


def _split_top(s: str) -> list[str]:
    parts, depth, quote, buf = [], 0, False, []
    for ch in s:
        if ch == "'":
            quote = not quote
        elif not quote and ch == "(":
            depth += 1
        elif not quote and ch == ")":
            depth -= 1
        if ch == "," and depth == 0 and not quote:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def _close_paren(text: str, start: int) -> int:
    depth, quote = 1, False
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "'":
            quote = not quote
        elif not quote and ch == "(":
            depth += 1
        elif not quote and ch == ")":
            depth -= 1
            if depth == 0:
                return i
    raise ValueError("unbalanced parentheses")


def normalise_type(t: str) -> str:
    t = re.sub(r"\s+", " ", t.strip().lower())
    return {"timestamp with time zone": "timestamptz", "int": "integer", "int4": "integer", "int8": "bigint"}.get(t, t)


def _param(text: str) -> Param:
    m = re.match(r"(?:in\s+)?(\w+)\s+(.+?)(?:\s+default\s+.+|\s*=\s*.+)?$", text.strip(), re.I | re.S)
    if not m:
        raise ValueError(f"cannot read parameter {text!r}")
    d = re.search(r"(?:\sdefault\s|\s*=\s*)(.+)$", text.strip(), re.I | re.S)
    return Param(m.group(1), normalise_type(m.group(2)), d.group(1).strip() if d else None)


@cache
def signatures() -> dict[str, tuple[Signature, ...]]:
    found: dict[str, list[Signature]] = {}
    for path in sorted((DB_DIR / "procs").rglob("*.sql")):
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for m in _CREATE_FN.finditer(text):
            end = _close_paren(text, m.end())
            raw = _split_top(text[m.end() : end])
            outs = [re.sub(r"^out\s+", "", p, flags=re.I) for p in raw if re.match(r"out\s", p, re.I)]
            params = tuple(_param(p) for p in raw if not re.match(r"out\s", p, re.I))
            ret = re.match(r"\s*returns\s+(setof\s+[\w.]+|table\s*\(|[\w.]+(?:\s+precision)?)", text[end + 1 :], re.I)
            if ret is None and outs:
                returns = "record(" + ", ".join(outs) + ")"
            elif ret is None:
                raise ValueError(f"{m.group(1)} in {path.name}: no returns clause")
            else:
                returns = ret.group(1).lower()
            if returns.startswith("table") and ret is not None:
                body_start = end + 1 + ret.end()
                returns = "table(" + text[body_start : _close_paren(text, body_start)] + ")"
            sig = Signature(m.group(1).lower(), params, returns)
            found.setdefault(sig.name, [])
            found[sig.name] = [s for s in found[sig.name] if s.types != sig.types] + [sig]
    return {k: tuple(v) for k, v in found.items()}


_JSON_KEY_READ = re.compile(r"(?:->>|->|\?)\s*'([a-z_][a-z0-9_]*)'")

JSON_SHAPES: dict[tuple[str, str], tuple[str, ...]] = {
    ("fleet.vehicles_list", "p_filter"): ("fleet.vehicle_filter_check", "core.page_offset"),
    ("fleet.vehicles_count", "p_filter"): ("fleet.vehicle_filter_check", "core.page_offset"),
    ("install.requests_list", "p_filter"): ("install.requests_list",),
    ("install.jobs_list", "p_filter"): ("install.jobs_scope", "install.jobs_matching", "core.page_offset"),
    ("install.jobs_count", "p_filter"): ("install.jobs_scope", "install.jobs_matching", "core.page_offset"),
    ("alerts.list_for_tenant", "p_filter"): ("alerts.list_for_tenant",),
    ("trips.engine_apply", "p_trips"): ("trips.engine_apply", "trips.trip_reasons", "trips.trip_details_apply"),
    ("trips.engine_apply", "p_events"): ("trips.engine_apply",),
    ("trips.history_apply", "p_trips"): ("trips.history_apply", "trips.trip_reasons", "trips.trip_details_apply"),
    ("trips.rerun_apply", "p_trips"): ("trips.rerun_apply", "trips.trip_reasons", "trips.trip_details_apply"),
    ("trips.engine_apply", "p_excursions"): ("trips.excursions_apply",),
    ("fleet.zone_routes_auto_publish", "p_routes"): ("fleet.zone_routes_auto_publish",),
    ("trips.history_apply", "p_excursions"): ("trips.excursions_apply",),
    ("trips.rerun_apply", "p_excursions"): ("trips.excursions_apply",),
    ("payments.inbox_mark_parsed", "p_parsed"): ("payments.inbox_mark_parsed", "payments.job_process_inbox"),
}
"""JSON arguments a procedure reads key by key, and the procedures that read them. Every key a wrapper sends must
be read by one of them, so a misspelt key fails here instead of being ignored by the database."""


@cache
def bodies() -> dict[str, str]:
    found: dict[str, str] = {}
    for path in sorted((DB_DIR / "procs").rglob("*.sql")):
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for m in _CREATE_FN.finditer(text):
            start = text.find("$$", m.end())
            end = text.find("$$", start + 2)
            found[m.group(1).lower()] = found.get(m.group(1).lower(), "") + text[start + 2 : end]
    return found


@cache
def json_keys_read(fns: tuple[str, ...]) -> frozenset[str]:
    return frozenset(k for fn in fns for k in _JSON_KEY_READ.findall(bodies()[fn]))


def _json_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value)
    if isinstance(value, list):
        return {k for v in value if isinstance(v, dict) for k in v}
    return set()


def check_json_keys(fn: str, sig: "Signature", args: tuple) -> None:
    for p, a in zip(sig.params, args, strict=False):
        readers = JSON_SHAPES.get((fn, p.name))
        if readers is None or not isinstance(a, str):
            continue
        unread = sorted(_json_keys(json.loads(a)) - json_keys_read(readers))
        if unread:
            raise ContractViolation(f"{fn}.{p.name}: keys {unread} are read by none of {list(readers)}")


_EVENTS_APPEND = re.compile(r"core\.events_append\(")
_EVENT_TYPE = re.compile(r"'([a-z_]+\.[a-z_]+)'")


@cache
def published_event_types() -> frozenset[str]:
    """The literal type of every `core.events_append` call in the procedures (the second argument; aggregates such
    as `'vehicle:' || id` never match the `schema.name` shape)."""
    found: set[str] = set()
    for path in (DB_DIR / "procs").rglob("*.sql"):
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for m in _EVENTS_APPEND.finditer(text):
            if t := _EVENT_TYPE.search(text, m.end(), m.end() + 300):
                found.add(t.group(1))
    return frozenset(found)


@cache
def grants() -> dict[tuple[str, tuple[str, ...]], frozenset[str]]:
    text = _strip_comments((DB_DIR / "grants.sql").read_text(encoding="utf-8"))
    out: dict[tuple[str, tuple[str, ...]], set[str]] = {}
    for m in _GRANT.finditer(text):
        types = tuple(normalise_type(t) for t in _split_top(m.group(2)))
        roles = {r.strip() for r in m.group(3).split(",") if r.strip()}
        out.setdefault((m.group(1).lower(), types), set()).update(roles)
    return {k: frozenset(v) for k, v in out.items()}


@cache
def composite_types() -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for path in sorted((DB_DIR / "types").glob("*.sql")):
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for m in _CREATE_TYPE.finditer(text):
            end = _close_paren(text, m.end())
            out[m.group(1).lower()] = [p.split()[0].strip('"') for p in _split_top(text[m.end() : end])]
        for m in _ADD_ATTR.finditer(text):
            out[m.group(1).lower()].append(m.group(2).strip('"'))
    return {k: tuple(v) for k, v in out.items()}


@cache
def _composite_columns(name: str) -> list[tuple[str, str]]:
    text = "".join(_strip_comments(p.read_text(encoding="utf-8")) for p in sorted((DB_DIR / "types").glob("*.sql")))
    cols: list[tuple[str, str]] = []
    for m in _CREATE_TYPE.finditer(text):
        if m.group(1).lower() == name:
            end = _close_paren(text, m.end())
            for p in _split_top(text[m.end() : end]):
                n, t = p.split(None, 1)
                cols.append((n.strip('"'), normalise_type(t)))
    for m in re.finditer(
        rf"alter\s+type\s+{re.escape(name)}\s+add\s+attribute\s+(?:if\s+not\s+exists\s+)?(\"?\w+\"?)\s+([\w\s\[\]]+?)\s*;",
        text,
        re.I,
    ):
        cols.append((m.group(1).strip('"'), normalise_type(m.group(2))))
    return cols


_CREATE_TABLE = re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?([a-z_]+\.[a-z0-9_]+)\s*\(", re.I)
_NOT_A_COLUMN = re.compile(r"(?:constraint|primary\s+key|unique|check|foreign\s+key|exclude|like)\b", re.I)
_COLUMN_END = re.compile(
    r"\s+(?:not|null|default|check|references|primary|unique|generated|constraint|collate)\b", re.I
)


def _table_column(text: str) -> tuple[str, str]:
    name, rest = text.split(None, 1)
    return name.strip('"'), normalise_type(_COLUMN_END.split(rest, maxsplit=1)[0])


@cache
def table_columns(name: str) -> tuple[tuple[str, str], ...] | None:
    """A table's row type, which a function returning the table returns: its columns in order, read from the
    migrations, with the columns later migrations add, drop or rename."""
    cols: list[tuple[str, str]] | None = None
    alter = re.compile(rf"alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?{re.escape(name)}\s+(.*?);", re.I | re.S)
    for path in sorted((DB_DIR / "migrations").glob("*.sql")):
        text = _strip_comments(path.read_text(encoding="utf-8"))
        for m in _CREATE_TABLE.finditer(text):
            if m.group(1).lower() == name:
                body = text[m.end() : _close_paren(text, m.end())]
                cols = [_table_column(p) for p in _split_top(body) if not _NOT_A_COLUMN.match(p)]
        for m in alter.finditer(text) if cols is not None else ():
            for action in _split_top(m.group(1)):
                if add := re.match(r"add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?(.+)$", action, re.I | re.S):
                    if not _NOT_A_COLUMN.match(add.group(1)):
                        cols.append(_table_column(add.group(1)))
                elif drop := re.match(r"drop\s+(?:column\s+)?(?:if\s+exists\s+)?\"?(\w+)\"?", action, re.I):
                    cols = [c for c in cols if c[0] != drop.group(1)]
                elif rename := re.match(r"rename\s+(?:column\s+)?\"?(\w+)\"?\s+to\s+\"?(\w+)\"?", action, re.I):
                    cols = [(rename.group(2), t) if n == rename.group(1) else (n, t) for n, t in cols]
    return tuple(cols) if cols is not None else None


def returns_columns(sig: Signature) -> list[tuple[str, str]] | None:
    r = sig.returns
    if r.startswith(("table(", "record(")):
        inner = r[r.index("(") + 1 : -1]
        return [(p.split(None, 1)[0].strip('"'), normalise_type(p.split(None, 1)[1])) for p in _split_top(inner)]
    base = r.removeprefix("setof ").strip()
    if base in composite_types():
        return _composite_columns(base)
    if (table := table_columns(base)) is not None:
        return list(table)
    return None


def returns_many(sig: Signature) -> bool:
    return sig.returns.startswith(("setof ", "table("))


def _strip_comments(text: str) -> str:
    return re.sub(r"--[^\n]*", "", text)


_NOW = datetime(2026, 10, 23, 6, 0, tzinfo=UTC)


def placeholder(sql_type: str) -> Any:
    t = normalise_type(sql_type)
    if t.endswith("[]"):
        return []
    return {
        "uuid": uuid4(),
        "text": "x",
        "integer": 1,
        "bigint": 1,
        "smallint": 1,
        "boolean": True,
        "timestamptz": _NOW,
        "date": _NOW.date(),
        "double precision": 1.0,
        "numeric": 1,
        "jsonb": "{}",
        "bytea": b"",
        "interval": timedelta(minutes=1),
    }.get(t, "x")


def _binds(sql_type: str, value: Any) -> bool:
    if value is None:
        return True
    t = normalise_type(sql_type)
    if t.endswith("[]"):
        return isinstance(value, (list, tuple))
    checks: dict[str, Callable[[Any], bool]] = {
        "uuid": lambda v: isinstance(v, UUID),
        "text": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "bigint": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "smallint": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "timestamptz": lambda v: isinstance(v, datetime) and v.tzinfo is not None,
        "date": lambda v: isinstance(v, date) and not isinstance(v, datetime),
        "double precision": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "jsonb": lambda v: isinstance(v, str),
        "bytea": lambda v: isinstance(v, (bytes, bytearray)),
        "interval": lambda v: isinstance(v, timedelta),
    }
    return checks.get(t, lambda _: True)(value)


class ContractViolation(AssertionError):
    pass


def check_call(role: str, fn: str, args: tuple) -> Signature:
    sigs = signatures().get(fn)
    if not sigs:
        raise ContractViolation(f"{fn} is not a published procedure")
    fitting = [s for s in sigs if s.fits(len(args))]
    if not fitting:
        shapes = ", ".join(f"{s.required}..{len(s.params)}" for s in sigs)
        raise ContractViolation(f"{fn} called with {len(args)} arguments, takes {shapes}")
    for sig in fitting:
        pairs = list(zip(sig.params, args, strict=False))
        overridden = [p.name for p, a in pairs if a is None and p.has_default and not p.null_default]
        if overridden:
            raise ContractViolation(f"{fn}: None for {overridden} replaces a non-null default; omit the argument")
        bad = [
            f"{p.name} {p.type} got {type(a).__name__}"
            for p, a in zip(sig.params, args, strict=False)
            if not _binds(p.type, a)
        ]
        if not bad:
            if role not in grants().get((fn, sig.types), frozenset()):
                raise ContractViolation(f"{fn}{sig.types} is not granted to {role}")
            check_json_keys(fn, sig, args)
            return sig
    raise ContractViolation(f"{fn}: {'; '.join(bad)}")


def synthetic_row(columns: list[tuple[str, str]]) -> dict[str, Any]:
    return {name: placeholder(t) for name, t in columns}


class RecordingDb:
    """A `Db` that checks every call against `db/` and answers from a script or from the declared return shape."""

    def __init__(self, role: str, script: dict[str, Any] | None = None):
        self.role = role
        self.script = dict(script or {})
        self.calls: list[tuple[str, tuple]] = []

    def args_of(self, fn: str) -> tuple:
        matches = [a for f, a in self.calls if f == fn]
        assert matches, f"{fn} was not called; calls: {[f for f, _ in self.calls]}"
        return matches[-1]

    def _answer(self, fn: str, args: tuple, sig: Signature) -> Any:
        if fn in self.script:
            v = self.script[fn]
            return v(*args) if callable(v) else v
        cols = returns_columns(sig)
        if cols is None:
            return None if sig.returns == "void" else placeholder(sig.returns.removeprefix("setof "))
        row = synthetic_row(cols)
        return [row] if returns_many(sig) else row

    async def call(self, fn: str, *args):
        sig = check_call(self.role, fn, args)
        self.calls.append((fn, args))
        out = self._answer(fn, args, sig)
        return out if isinstance(out, list) else [out]

    async def call_one(self, fn: str, *args):
        sig = check_call(self.role, fn, args)
        self.calls.append((fn, args))
        out = self._answer(fn, args, sig)
        if isinstance(out, list):
            return out[0] if out else None
        return out

    async def call_value(self, fn: str, *args):
        sig = check_call(self.role, fn, args)
        if returns_columns(sig) is not None:
            raise ContractViolation(f"{fn} returns rows; call_value would raise TypeError on the real Db")
        self.calls.append((fn, args))
        return self._answer(fn, args, sig)


def assert_matches_type(cls: type, sql_type: str, pending: tuple[str, ...] = ()) -> None:
    """`pending` names the columns a stepped change appends: the database may carry them before the model does, and
    `from_row` ignores them until it does. Drop it once the model has them."""
    names, cols = field_names(cls), composite_types()[sql_type]
    assert cols in (names, names + pending), f"{cls.__name__} fields {names} differ from {sql_type} {cols}"


def assert_matches_returns(cls: type, fn: str, pending: tuple[str, ...] = ()) -> None:
    (sig,) = signatures()[fn]
    cols = returns_columns(sig)
    assert cols is not None, f"{fn} returns no columns"
    names = field_names(cls)
    assert tuple(n for n, _ in cols) in (names, names + pending), f"{cls.__name__} differs from {fn} {cols}"


_SCALAR_SQL = {
    "uuid",
    "text",
    "integer",
    "bigint",
    "smallint",
    "timestamptz",
    "date",
    "double precision",
    "interval",
    "time",
    "uuid[]",
}


def _distinct(hint: Any, i: int, examples: dict[type, Any]) -> Any:
    origin = get_origin(hint)
    if origin in (Union, UnionType):
        options = [a for a in get_args(hint) if a is not type(None)]
        for a in options:
            if isinstance(a, type) and a in examples:
                return examples[a]
        return _distinct(options[0], i, examples)
    if origin is Literal:
        return get_args(hint)[0]
    if origin in (list, tuple, Sequence):
        (inner, *_) = get_args(hint) or (Any,)
        return [uuid4()] if inner is UUID else []
    if origin in (dict, Mapping):
        return {}
    if hint in examples:
        return examples[hint]
    simple: dict[Any, Callable[[], Any]] = {
        UUID: uuid4,
        str: lambda: f"v{i}x",
        int: lambda: 100 + i,
        float: lambda: 0.5 + i,
        bool: lambda: True,
        bytes: lambda: b"x",
        datetime: lambda: _NOW + timedelta(minutes=i + 1),
        date: lambda: _NOW.date() + timedelta(days=i + 1),
        timedelta: lambda: timedelta(minutes=i + 1),
        time: lambda: time(i % 24, 30),
    }
    if hint in simple:
        return simple[hint]()
    raise ContractViolation(f"no example for {hint!r}; pass one in examples")


async def assert_arguments_line_up(wrapper: Any, method: str, examples: dict[type, Any]) -> set[str]:
    """Calls `method` with a distinct value per parameter and checks that every procedure parameter `p_<name>`
    received the wrapper's `<name>`, so two same-typed arguments in the wrong order fail. Returns the names that
    were checked, for the caller to assert that the check reached every argument a swap could hit."""
    db: RecordingDb = wrapper.db
    fn = getattr(wrapper, method)
    hints = get_type_hints(fn)
    params = [p for p in inspect.signature(fn).parameters.values() if p.kind not in (p.VAR_KEYWORD, p.VAR_POSITIONAL)]
    values = {p.name: _distinct(hints.get(p.name, Any), i, examples) for i, p in enumerate(params)}
    before = len(db.calls)
    await fn(**values)
    checked: set[str] = set()
    for proc, args in db.calls[before:]:
        sig = check_call(db.role, proc, args)
        for p, a in zip(sig.params, args, strict=False):
            name = p.name.removeprefix("p_")
            name = name if name in values else name + "_"
            expected = values.get(name)
            if expected is None or p.type not in _SCALAR_SQL or isinstance(expected, bool):
                continue
            if not (a == expected or (isinstance(a, (list, tuple)) and list(a) == list(expected))):
                raise ContractViolation(f"{type(wrapper).__name__}.{method}: {proc}.{p.name} got {a!r}, not {name}")
            checked.add(name)
    return checked
