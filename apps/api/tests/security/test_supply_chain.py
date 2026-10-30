"""Supply chain and deploy assertions. Enforces REVIEW R1.6, R7.1, R10.1, R10.2, R10.3 and threat-model delta 5."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
API = ROOT / "apps" / "api"
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml")) + sorted(
    (ROOT / ".github" / "workflows").glob("*.yaml")
)
SHA = re.compile(r"^[0-9a-f]{40}$")
USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")
DANGEROUS_EXPR = re.compile(
    r"\$\{\{\s*(github\.event\.|github\.head_ref|github\.event_name\s*==|inputs\.|steps\.[^}]*outputs\.)"
)


def run_blocks(text: str):
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", line)
        if m:
            indent = len(m.group(1))
            rest = m.group(2).strip()
            if rest and not rest.startswith(("|", ">")):
                yield i + 1, rest
                i += 1
                continue
            j = i + 1
            while j < len(lines) and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) > indent):
                yield j + 1, lines[j]
                j += 1
            i = j
            continue
        i += 1


def test_workflows_exist():
    assert WORKFLOWS, "no workflows found"


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_full_sha(workflow):
    unpinned = []
    for n, line in enumerate(workflow.read_text(encoding="utf-8").splitlines(), 1):
        m = USES.match(line)
        if not m:
            continue
        ref = m.group(1)
        if ref.startswith(("docker://", "./")):
            continue
        _, _, version = ref.partition("@")
        if not SHA.match(version):
            unpinned.append(f"{workflow.name}:{n}: {ref}")
    assert unpinned == []


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_no_event_data_interpolated_into_run_steps(workflow):
    bad = [
        f"{workflow.name}:{n}: {line.strip()}"
        for n, line in run_blocks(workflow.read_text(encoding="utf-8"))
        if DANGEROUS_EXPR.search(line)
    ]
    assert bad == []


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda p: p.name)
def test_token_permissions_are_read_only(workflow):
    text = workflow.read_text(encoding="utf-8")
    m = re.search(r"^permissions:\s*(.*)$", text, re.M)
    assert m, "top-level permissions block missing"
    block_start = m.end()
    block = text[block_start:].split("\n\n", 1)[0] if not m.group(1).strip() else m.group(1)
    assert "write" not in block, block
    assert ("contents: read" in block) or (m.group(1).strip() in ("read-all", "{}")), block


def test_deploy_installs_only_from_the_hashed_lockfile():
    text = (ROOT / "deploy" / "deploy.sh").read_text(encoding="utf-8")
    assert "--require-hashes" in text
    assert "--no-index" in text
    for line in text.splitlines():
        if "pip" in line and "install" in line:
            assert "||" not in line, f"unverified fallback on: {line.strip()}"
            assert not re.search(r'install\s+(--quiet\s+)?"?\$TARGET"?\s*$', line), line


def test_deploy_env_file_must_be_root_owned_0600():
    text = (ROOT / "deploy" / "deploy.sh").read_text(encoding="utf-8")
    assert "root:600" in text


FORBIDDEN_CODE = {
    "eval": re.compile(r"(?<![\w.])eval\("),
    "exec": re.compile(r"(?<![\w.])exec\("),
    "pickle": re.compile(r"^\s*(import pickle|from pickle)", re.M),
    "marshal": re.compile(r"^\s*(import marshal|from marshal)", re.M),
    "shelve": re.compile(r"^\s*(import shelve|from shelve)", re.M),
    "yaml.load": re.compile(r"yaml\.load\((?![^)]*SafeLoader)"),
    "jinja2": re.compile(r"^\s*(import jinja2|from jinja2)", re.M),
    "dynamic import": re.compile(r"importlib\.import_module\((?!\s*[\"'])"),
}
OUTBOUND = re.compile(
    r"^\s*(import httpx|from httpx|import requests|from requests"
    r"|import urllib\.request|from urllib\.request|import aiohttp)",
    re.M,
)
SUBPROCESS = re.compile(r"^\s*(import subprocess|from subprocess)", re.M)


def rada_files():
    return sorted(p for p in (API / "rada").rglob("*.py"))


def test_no_dynamic_code_loading_anywhere_in_rada():
    hits = []
    for path in rada_files():
        text = path.read_text(encoding="utf-8")
        for name, rx in FORBIDDEN_CODE.items():
            if rx.search(text):
                hits.append(f"{path.relative_to(API)}: {name}")
    assert hits == []


def test_outbound_http_only_in_adapters_and_ops():
    hits = [
        str(p.relative_to(API))
        for p in rada_files()
        if OUTBOUND.search(p.read_text(encoding="utf-8"))
        and not p.relative_to(API).as_posix().startswith(("rada/adapters/", "rada/ops/"))
    ]
    assert hits == []


def test_subprocess_only_in_ops():
    hits = [
        str(p.relative_to(API))
        for p in rada_files()
        if SUBPROCESS.search(p.read_text(encoding="utf-8"))
        and not p.relative_to(API).as_posix().startswith("rada/ops/")
    ]
    assert hits == []


def test_pyproject_has_lower_bounds_and_no_git_dependencies():
    text = (API / "pyproject.toml").read_text(encoding="utf-8")
    deps = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S).group(1)
    for dep in re.findall(r'"([^"]+)"', deps):
        assert re.search(r"[>=~]=", dep), f"unbounded dependency: {dep}"
        assert not re.search(r"@|://|^(git|hg|svn|bzr)\+", dep), f"direct reference, not an index pin: {dep}"
