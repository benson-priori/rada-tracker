"""Rada shares a 2 GB droplet with the Business Central application, and the user declined a paid resize
(2026-10-30). Each long-running unit is capped, and if the host as a whole runs out, the kernel picks a Rada
process before the other application: the web apps first, the tracker listener last."""

import re

import pytest

from tests.ops.conftest import REPO

SYSTEMD = REPO / "deploy" / "systemd"
OOM_ORDER = {"rada-listener": 100, "rada-api": 300, "rada-worker": 300, "rada-web-owner": 500, "rada-web-office": 500}


def directive(unit: str, name: str) -> str:
    found = re.findall(rf"(?m)^{name}=(.+)$", (SYSTEMD / f"{unit}.service").read_text(encoding="utf-8"))
    assert len(found) == 1, (unit, name, found)
    return found[0]


@pytest.mark.parametrize("unit", sorted(OOM_ORDER))
def test_every_long_running_unit_is_capped_and_yields_before_the_other_application(unit):
    assert re.fullmatch(r"\d+M", directive(unit, "MemoryMax"))
    assert int(directive(unit, "OOMScoreAdjust")) == OOM_ORDER[unit]


@pytest.mark.parametrize("unit", ["rada-web-owner", "rada-web-office"])
def test_the_node_heap_cap_leaves_room_under_the_units_memory_cap(unit):
    text = (SYSTEMD / f"{unit}.service").read_text(encoding="utf-8")
    heap = re.search(r"(?m)^Environment=NODE_OPTIONS=--max-old-space-size=(\d+)$", text)
    assert heap, "without a heap cap V8 sizes itself from the host's RAM, not the unit's cap"
    assert int(heap.group(1)) * 1.5 <= int(directive(unit, "MemoryMax").removesuffix("M"))
