"""No literal bidirectional control character anywhere in the repository (Trojan Source, CVE-2021-42574). A tool or
a heredoc can turn an escape into the character itself, which renders invisibly or reorders the text a reviewer
reads; it happened in tests, a status file and this board on 2026-10-23. Hostile values are written as escapes
(`\\u202e`), which decode to the same string."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
SKIP = {
    ".git",
    ".claude",
    ".venv",
    "node_modules",
    "__pycache__",
    ".local",
    ".next",
    ".ruff_cache",
    ".pytest_cache",
    "dist",
}
"""Build copies of third-party files, gitignored: scanned at their source in node_modules, which is skipped."""
GENERATED = {"apps/frontend/apps/web/owner/public/maplibre-gl-worker.mjs"}
TEXT = {
    ".py",
    ".md",
    ".sql",
    ".json",
    ".jsonl",
    ".toml",
    ".txt",
    ".yml",
    ".yaml",
    ".sh",
    ".ps1",
    ".cfg",
    ".ini",
    ".conf",
    ".service",
    ".timer",
    ".ts",
    ".tsx",
    ".js",
    ".cjs",
    ".mjs",
    ".css",
    ".html",
    ".csv",
    ".env",
    ".example",
}
INVISIBLE = re.compile(
    f"[{chr(0x202A)}-{chr(0x202E)}{chr(0x2066)}-{chr(0x2069)}"
    f"{chr(0x200B)}-{chr(0x200D)}{chr(0x2060)}{chr(0x00AD)}{chr(0xFEFF)}]"
)
"""Bidi controls, zero-width characters, the soft hyphen and the BOM: text a reviewer cannot see."""


def text_files() -> list[Path]:
    out = []
    stack = [ROOT]
    while stack:
        for path in stack.pop().iterdir():
            if path.is_dir():
                if path.name not in SKIP:
                    stack.append(path)
            elif path.relative_to(ROOT).as_posix() in GENERATED:
                continue
            elif path.suffix in TEXT or path.name in {"Caddyfile", "Dockerfile", ".gitattributes", ".gitleaks.toml"}:
                out.append(path)
    return out


def test_no_literal_invisible_character_in_the_repository():
    found = [
        f"{path.relative_to(ROOT)}:{n}: U+{ord(m.group()):04X}"
        for path in text_files()
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1)
        for m in INVISIBLE.finditer(line)
    ]
    assert not found, "write these as escapes:\n" + "\n".join(found)


def test_the_scan_reaches_every_tree():
    files = {p.relative_to(ROOT).parts[0] for p in text_files()}
    assert {"apps", "docs", "deploy", ".github"} <= files
    assert any(p.suffix == ".sql" for p in text_files())
