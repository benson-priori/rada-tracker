"""Where a metered gateway's purpose is bound. Every composition passes `purpose` as a literal, so it is never read
from an event payload, a request or a setting, and only the worker's composition may bind `security`: the API's
gateways (OTP, invites) have no way to send from the security reserve. The database holds the same line by grant,
since only `rada_worker` may call `alerts.sms_budget_reserve_security`."""

import ast
from pathlib import Path

from rada.adapters.sms.meter import PURPOSES
from tests.contract import grants

RADA = Path(__file__).resolve().parents[3] / "rada"
PLUMBING = RADA / "adapters" / "sms"
COMPOSERS = {"select", "with_cost_reporting", "MeteredSms"}
SECURITY_ALLOWED = {"worker/compose.py"}


def _name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return None


def _bindings() -> list[tuple[str, int, ast.expr]]:
    found = []
    for path in RADA.rglob("*.py"):
        if PLUMBING in path.parents:
            continue
        where = path.relative_to(RADA).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = _name(node.func)
            if name in COMPOSERS:
                found += [(where, node.lineno, k.value) for k in node.keywords if k.arg == "purpose"]
            elif name == "reserve":
                found += [
                    (where, node.lineno, a) for a in node.args if isinstance(a, ast.Constant) and a.value in PURPOSES
                ]
    return found


def test_every_composition_binds_its_purpose_as_a_literal():
    bindings = _bindings()
    assert {(w, v.value) for w, _, v in bindings if isinstance(v, ast.Constant)} >= {
        ("api/app.py", "otp"),
        ("api/app.py", "notice"),
        ("worker/compose.py", "notice"),
    }, "the scan found the known compositions"
    computed = [f"{w}:{line}" for w, line, v in bindings if not (isinstance(v, ast.Constant) and v.value in PURPOSES)]
    assert computed == [], "a purpose read from a variable could come from a payload, a request or a setting"


def test_only_the_worker_composition_binds_security():
    security = {w for w, _, v in _bindings() if isinstance(v, ast.Constant) and v.value == "security"}
    assert security <= SECURITY_ALLOWED


def test_only_the_workers_role_is_granted_the_security_reserve():
    roles = {r for (fn, _), held in grants().items() if fn == "alerts.sms_budget_reserve_security" for r in held}
    assert roles == {"rada_worker"}, "the API's role could otherwise reserve as security, whatever its gateways bind"
