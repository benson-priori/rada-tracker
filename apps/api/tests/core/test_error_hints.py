"""A hint is the code a client acts on and its SQLSTATE picks the HTTP status (`rada.core.errors`), so the three
sources must agree: what the procedures raise, what `db/errors.md` lists and what `db/CONTRACT.md` names."""

import re
from collections import defaultdict
from functools import cache

from tests.contract import DB_DIR

RAISE = re.compile(r"errcode\s*=\s*'(RD\d{3})'\s*,\s*hint\s*=\s*'([a-z][a-z0-9_]*)'")
DOC_ROW = re.compile(r"^\|\s*`([a-z][a-z0-9_]*)`\s*\|\s*(RD\d{3})", re.M)
CONTRACT_HINT = re.compile(r"RD\d{3}\s+`?([a-z][a-z0-9_]*)`?")


@cache
def raised() -> dict[str, frozenset[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for path in [*(DB_DIR / "procs").rglob("*.sql"), *(DB_DIR / "migrations").glob("*.sql")]:
        text = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        for state, hint in RAISE.findall(text):
            found[hint].add(state)
    return {h: frozenset(s) for h, s in found.items()}


def documented() -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for hint, state in DOC_ROW.findall((DB_DIR / "errors.md").read_text(encoding="utf-8")):
        found[hint].add(state)
    return found


def test_every_raised_hint_is_documented_and_every_documented_hint_is_raised():
    assert set(raised()) == set(documented())


def test_every_hint_the_contract_names_is_raised():
    named = set(CONTRACT_HINT.findall((DB_DIR / "CONTRACT.md").read_text(encoding="utf-8")))
    assert named <= set(raised())


def test_a_hint_means_one_status_wherever_it_is_raised():
    split = {h for h, states in raised().items() if len(states) > 1}
    assert split == set(), f"hints raised with two SQLSTATEs: {sorted(split)}"


def test_errors_md_gives_the_status_the_procedures_raise():
    docs = documented()
    wrong = {h: (sorted(docs[h]), sorted(s)) for h, s in raised().items() if docs[h] != s}
    assert wrong == {}
