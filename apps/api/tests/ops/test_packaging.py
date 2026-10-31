"""The release installs rada as a wheel, which carries only the .py files unless pyproject names the others, so a data
file left unnamed works from the checkout and is missing on the droplet."""

import tomllib
from fnmatch import fnmatch
from pathlib import Path

API = Path(__file__).resolve().parents[2]


def test_every_data_file_in_the_package_is_named_for_the_wheel():
    named = tomllib.loads((API / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["package-data"]
    files = [
        p.relative_to(API)
        for p in (API / "rada").rglob("*")
        if p.is_file() and p.suffix not in (".py", ".pyc") and "__pycache__" not in p.parts
    ]

    unnamed = [
        str(f)
        for f in files
        if not any(
            fnmatch(f.as_posix(), f"{pkg.replace('.', '/')}/{glob}") for pkg, globs in named.items() for glob in globs
        )
    ]

    assert files and unnamed == []
