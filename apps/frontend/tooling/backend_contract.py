"""Inspect the supplied API archive without importing or executing its code."""

import argparse
import ast
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

SOURCES = (
    "rada/api/security/models.py",
    "rada/api/security/routers/auth.py",
    "rada/api/security/routers/sessions.py",
    "rada/api/security/errors.py",
    "rada/api/security/deps.py",
    "rada/identity/actor.py",
    "rada/identity/policy.py",
    "rada/identity/sessions.py",
    "rada/fleet/models.py",
    "rada/install/models.py",
    "rada/trips/models.py",
    "rada/payments/models.py",
    "rada/alerts/models.py",
    "rada/reports/models.py",
    "rada/billing/models.py",
    "rada/devices/admin.py",
)

# Reviewed behavior is hashed as evidence, not treated as a generated HTTP schema.
BEHAVIOR_SOURCES = (
    "rada/identity/service.py",
    "rada/identity/devices.py",
    "rada/install/checks.py",
    "db/procs/install/120_job_activate.sql",
)


def snapshot(archive: Path) -> dict:
    result = {"archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(), "sources": {}, "routes": [], "models": {}, "aliases": {}}
    with ZipFile(archive) as zipped:
        for source in SOURCES:
            raw = zipped.read(f"api/{source}")
            result["sources"][source] = hashlib.sha256(raw).hexdigest()
            tree = ast.parse(raw.decode("utf-8"), filename=source)
            for node in tree.body:
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Subscript):
                    for name in node.targets:
                        if isinstance(name, ast.Name):
                            result["aliases"][f"{source}:{name.id}"] = ast.unparse(node.value)
                if isinstance(node, ast.ClassDef):
                    fields = {child.target.id: ast.unparse(child.annotation) for child in node.body
                              if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name)}
                    if fields:
                        result["models"][f"{source}:{node.name}"] = fields
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for decorator in node.decorator_list:
                    if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                        continue
                    if decorator.func.attr not in {"get", "post", "put", "patch", "delete"} or not decorator.args:
                        continue
                    path = decorator.args[0]
                    if not isinstance(path, ast.Constant) or not isinstance(path.value, str):
                        continue
                    keywords = {kw.arg: ast.unparse(kw.value) for kw in decorator.keywords}
                    body = next((arg for arg in node.args.args if arg.arg == "body"), None)
                    result["routes"].append({
                        "method": decorator.func.attr.upper(), "path": path.value,
                        "request": ast.unparse(body.annotation) if body and body.annotation else None,
                        "response": keywords.get("response_model"),
                        "status": keywords.get("status_code", "200"), "source": source,
                    })
        for source in BEHAVIOR_SOURCES:
            result["sources"][source] = hashlib.sha256(zipped.read(f"api/{source}")).hexdigest()
    result["routes"].sort(key=lambda route: (route["path"], route["method"]))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = Path(__file__).resolve().parents[1] / "contracts" / "backend.snapshot.json"
    actual = snapshot(args.archive)
    if args.check:
        if json.loads(target.read_text()) != actual:
            raise SystemExit("Backend contract changed. Review the diff before updating frontend bindings.")
        print(f"Backend evidence matches: {len(actual['routes'])} routes, {len(actual['models'])} models.")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(actual, indent=2, sort_keys=True) + "\n")
    print(f"Recorded {len(actual['routes'])} routes and {len(actual['models'])} models without executing backend code.")


if __name__ == "__main__":
    main()
