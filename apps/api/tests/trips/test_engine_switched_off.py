"""Engine version 3 ships switched off. The release that adds it must not build a single tenant's trips with
it: a tenant is on version 3 only after a staff super switches that tenant over and someone watches the diff
report. Three things hold that: `trips.tenant_engine` is empty after the migrations, `trips.engine_version_for`
answers 2 for a tenant with no row, and no module builds `V3` without first reading that tenant's switch."""

from datetime import date
from pathlib import Path
from uuid import uuid4

import rada
from rada.trips import machine, outings
from rada.trips.engines import V2, V3, per_tenant
from rada.trips.machine import MachineConfig

RADA = Path(rada.__file__).parent
NOISE_KINDS = {"loop", "garage", "car_wash", "fuel", "positioning"}


def sources() -> list[tuple[str, str]]:
    return [(p.relative_to(RADA).as_posix(), p.read_text(encoding="utf-8")) for p in RADA.rglob("*.py")]


def test_the_two_engine_versions_are_the_numbers_the_switch_names():
    assert (machine.MACHINE_VERSION, outings.OUTING_VERSION) == (2, 3)
    assert (V2().version, V3().version) == (2, 3)


async def test_the_worker_builds_a_tenant_the_switch_leaves_alone_with_version_2():
    async def thresholds() -> MachineConfig:
        return MachineConfig()

    async def unswitched(tenant) -> int:
        return 2

    async def none_adopted(tenant, at):
        return None

    assert (await per_tenant(unswitched, thresholds, none_adopted)(uuid4(), date(2026, 12, 9))).version == 2


REPLAY_ONLY = {"ops/trips_compare_cli.py", "trips/evaluation/rules.py"}
"""The compare tool runs version 3 beside version 2 in memory to make the diff report the switch is decided on. It
reads no tenant switch because it changes none: it applies nothing, so it cannot put a tenant on version 3. The
nightly rules preview replays the proposed rules the same way and saves what they would build in its own tables,
never as trips; `trips/evaluation/rules.py` is where both build that candidate. The worker builds a proposal a fleet
adopted there too, but only through `engines.per_tenant`, which reads the switch first and uses the proposal only when
it is for the engine the fleet is switched to."""

REPLAYS = REPLAY_ONLY | {"trips/rules_preview.py"}
"""The replays, the nightly preview among them, which builds through `trips/evaluation/rules.py`."""

BUILDS_V3 = ("V3(", "candidate_engine(")
"""Building version 3 directly, or through the candidate builder both replays share."""


def test_version_3_is_built_only_where_a_tenants_switch_is_read():
    texts = dict(sources())
    builders = {rel for rel, text in texts.items() if any(b in text for b in BUILDS_V3)}
    unswitched = sorted(rel for rel in builders if "engine_version_for" not in texts[rel] and rel not in REPLAY_ONLY)
    assert unswitched == [], f"these build engine version 3 without reading the tenant's switch: {unswitched}"
    assert builders >= REPLAY_ONLY, f"this list names a module that no longer exists: {sorted(REPLAY_ONLY - builders)}"


def test_the_replay_only_modules_apply_nothing():
    for rel, text in sources():
        if rel in REPLAYS:
            assert ".apply(" not in text, f"{rel} writes what it replays, so it could put a tenant on version 3"


async def test_no_tenant_is_on_version_3_after_the_migrations(admin):
    assert await admin.fetchval("select count(*) from trips.tenant_engine where engine_version = 3") == 0


async def test_a_tenant_with_no_switch_is_built_by_version_2(admin):
    assert await admin.fetchval("select trips.engine_version_for($1)", uuid4()) == 2


async def test_the_seed_hides_every_kind_of_noise_run_from_every_fleet(admin):
    rows = await admin.fetch("select kind, visible from trips.noise_visibility where scope = 'platform'")
    assert {r["kind"] for r in rows} == NOISE_KINDS
    assert [r["kind"] for r in rows if r["visible"]] == []
