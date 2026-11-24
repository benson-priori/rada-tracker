import ast
import re
import sys
from importlib.metadata import packages_distributions

from tests.ops.conftest import REPO

API = REPO / "apps" / "api"
LOCK = API / "requirements.lock"
EXEMPT: dict[str, str] = {}


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def locked() -> set[str]:
    return {canonical(name) for name in re.findall(r"^([A-Za-z0-9_.-]+)==", LOCK.read_text(), re.MULTILINE)}


def runtime_imports() -> set[str]:
    names: set[str] = set()
    for path in (API / "rada").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module.split(".")[0])
    return names - set(sys.stdlib_module_names) - {"rada"} - EXEMPT.keys()


def test_every_runtime_import_is_installed_from_the_deploy_lock():
    """deploy.sh installs only requirements.lock, so a package that CI gets from the dev extra would be missing on the
    host and the first radactl call would fail on import."""
    distributions = packages_distributions()
    lock = locked()
    missing = sorted(
        name
        for name in runtime_imports()
        if not any(canonical(dist) in lock for dist in distributions.get(name, [name]))
    )
    assert not missing, f"imported under rada/ but not in requirements.lock: {missing}"
