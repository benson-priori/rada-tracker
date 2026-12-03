"""`radactl stages load` and `radactl zones auto`: a load needs a key for any file but the bundled one and an actor
unless it only checks; zones auto writes nothing without --yes, runs as the worker, and says in plain words what it
built, what it published and what it left out."""

import argparse
import asyncio
import io
import json
from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

from rada.core.errors import Invalid
from rada.ops import cli, staff_cli, trips_compare_cli, zones_cli
from rada.ops.zones_cli import REFUSALS, _n, auto, load, render_plan, render_published
from rada.trips import autozones as az
from rada.trips.autozones import Known, Source
from rada.trips.passenger_names import ApprovedStage, PassengerNames
from rada.trips.route_match import Fit
from rada.trips.stages import BUNDLED_KEY, Catalogue, Loaded
from rada.trips.zones import ZoneSet
from tests.trips.test_autozones import CAT, NOW, R1, FakeSide, day, evidence, night
from tests.trips.test_stages import doc
from tests.trips.tracks import BASE, T0, Track

TENANT = uuid4()


@dataclass
class Side(FakeSide):
    cat: Catalogue | None = None
    known_zones: list[Known] = field(default_factory=list)
    result: az.Published | None = None
    publishes: list[tuple[UUID, az.AutoPlan]] = field(default_factory=list)
    previewed: az.Preview | None = None
    names: PassengerNames = field(default_factory=PassengerNames)

    async def preview(self, tenant: UUID, plan: az.AutoPlan) -> az.Preview:
        assert self.previewed is not None
        return self.previewed

    async def catalogue(self) -> Catalogue | None:
        return self.cat

    async def passenger_names(self) -> PassengerNames:
        return self.names

    async def known(self, tenant: UUID) -> list[Known]:
        return self.known_zones

    async def publish(self, tenant: UUID, plan: az.AutoPlan) -> az.Published:
        self.publishes.append((tenant, plan))
        assert self.result is not None
        return self.result


def a_day_on_route_a_to_d(**over) -> Side:
    t = Track(at=T0).dwell(3 * 3600).drive(east_m=9000).dwell(2 * 3600).drive(east_m=-9000)
    return Side([Source(uuid4(), "111", T0 - timedelta(days=1), None)], {"111": t.positions}, cat=CAT, **over)


def published(version: int = 4, changed: bool = True, zones: int = 3, main: int = 2, demoted: int = 0):
    return az.Published(uuid4(), version, changed, zones, main, demoted)


def run_auto(side: Side, yes: bool) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = asyncio.run(auto(argparse.Namespace(tenant=TENANT, yes=yes), side, out, err, NOW))
    return code, out.getvalue(), err.getvalue()


def run_new_zones(side: Side) -> tuple[ZoneSet | None, str]:
    out, err = io.StringIO(), io.StringIO()
    found = asyncio.run(trips_compare_cli.new_zones(TENANT, side, None, out, err, NOW))
    return found, out.getvalue()


def test_new_zones_are_printed_and_handed_to_the_replay_and_never_published():
    proposed = ZoneSet(9, ())
    side = a_day_on_route_a_to_d(previewed=az.Preview(proposed, True, 1))

    found, printed = run_new_zones(side)

    assert found is proposed
    assert "automatic zones for tenant" in printed
    assert "publishing them would make version 9, with 1 termini on a night spot made plain zones" in printed
    assert "it has not been published" in printed
    assert side.publishes == []


def test_new_zones_the_same_as_the_published_ones_are_not_replayed_again():
    side = a_day_on_route_a_to_d(previewed=az.Preview(ZoneSet(4, ()), False, 0))

    found, printed = run_new_zones(side)

    assert found is None
    assert "publishing them would change nothing" in printed


def test_new_zones_with_no_vehicle_to_build_from_say_so():
    found, printed = run_new_zones(Side([], {}))

    assert found is None
    assert "no active vehicle with a tracker" in printed


def test_a_refusal_of_the_new_zones_is_said_in_the_words_of_the_publish():
    for hint in ("zones_invalid", "night_invalid", "vehicle_not_found", "zone_set_empty", "main_zone_required"):
        assert trips_compare_cli.REFUSALS[hint] == REFUSALS[hint]


def test_compare_replays_over_the_published_zones_alone_unless_it_is_asked_for_new_ones():
    parser = argparse.ArgumentParser()
    trips_compare_cli.add_compare_command(parser.add_subparsers(), {})

    plain = parser.parse_args(["compare", "--tenant", str(TENANT)])
    asked = parser.parse_args(["compare", "--tenant", str(TENANT), "--new-zones"])

    assert (plain.new_zones, asked.new_zones) == (False, True)


def rendered(plan: az.AutoPlan, catalogue: Catalogue | None = None, ev: list[az.Evidence] | None = None) -> str:
    out = io.StringIO()
    render_plan(TENANT, catalogue, ev or [evidence(day(0))], plan, out)
    return out.getvalue()


@pytest.fixture
def catalogue_file(tmp_path):
    path = tmp_path / "stages.json"
    path.write_text(json.dumps(doc()), encoding="utf-8")
    return path


@pytest.fixture
def no_database(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a check or a refused load must never reach the database")

    monkeypatch.setattr(zones_cli, "run", refuse)


def test_without_yes_the_plan_is_printed_and_nothing_is_published():
    side = a_day_on_route_a_to_d()

    code, out, err = run_auto(side, yes=False)

    assert code == 0 and side.publishes == []
    assert out.endswith("preview only, nothing was written: --yes publishes these as the system\n")
    assert "named after catalogue test" in out and "2 zones, 2 of them termini" in out
    terminus_rows = [line for line in out.splitlines() if line.startswith("terminus ")]
    assert [row.split()[-2:] for row in terminus_rows] == [["Stage", "A"], ["Stage", "D"]]
    assert f"read {len(side.by_imei['111'])} positions of vehicle {side.links[0].vehicle}\n" in err


def test_an_approved_stage_names_the_zone_it_holds_ahead_of_the_catalogue():
    side = a_day_on_route_a_to_d(names=PassengerNames((ApprovedStage("Konja", *BASE, 120),)))

    code, out, _ = run_auto(side, yes=False)

    terminus_rows = [line for line in out.splitlines() if line.startswith("terminus ")]
    assert code == 0 and [row.split()[-1] for row in terminus_rows] == ["Konja", "D"]


def test_with_yes_the_plan_built_is_the_plan_published_and_the_version_is_named():
    side = a_day_on_route_a_to_d(result=published(version=4, zones=3, main=2))

    code, out, _ = run_auto(side, yes=True)

    ((tenant, plan),) = side.publishes
    assert code == 0 and tenant == TENANT and [z.name for z in plan.zones] == ["Stage A", "Stage D"]
    assert out.endswith(
        "published version 4 as the system: the set now holds 3 zones, the owner's included, 2 of them termini\n"
    )
    assert "preview only" not in out and "made plain zones" not in out


def test_an_unchanged_set_says_the_current_version_stays():
    side = a_day_on_route_a_to_d(result=published(version=3, changed=False))

    code, out, _ = run_auto(side, yes=True)

    assert code == 0 and out.endswith("nothing changed: version 3 stays current, and the zones were marked as seen\n")
    assert "published version" not in out


def test_termini_moved_off_a_night_spot_are_counted_in_the_published_line():
    out = io.StringIO()

    render_published(published(version=5, zones=1, main=1, demoted=2), out)

    assert out.getvalue() == (
        "published version 5 as the system: the set now holds 1 zone, the owner's included, 1 of them termini; "
        "2 termini on a night spot were made plain zones\n"
    )


def test_a_tenant_with_no_linked_tracker_builds_nothing_and_fails():
    side = Side([], {}, cat=CAT, result=published())

    code, out, _ = run_auto(side, yes=True)

    assert code == 1 and side.publishes == []
    assert out == f"tenant {TENANT} has no active vehicle with a tracker linked; nothing to build\n"


def test_with_no_terminus_and_no_catalogue_the_operator_is_told_both():
    out = rendered(az.plan([evidence(night(0))], None, [], NOW))

    assert "none is named after a stage: run `radactl stages load` first" in out
    assert out.endswith("no terminus was found: the publish needs one, unless the owner's own zones hold one\n")
    assert "1 zone, 0 of them termini; 1 night spot of 1 vehicle, never termini" in out


def test_places_left_out_and_zones_retired_are_listed():
    places = [day(1000 * i, still_s=10000 - i) for i in range(201)]
    known = [Known("cell:gone", None, NOW - timedelta(days=61))]

    out = rendered(az.plan([evidence(*places)], None, known, NOW))

    assert "not published: 1 place the owner removed, on a zone already listed, or past the 200 zones" in out
    assert "retires 1 automatic zone unseen for 60 days: cell:gone\n" in out
    assert "no terminus was found" not in out


def test_a_vehicle_s_routes_are_shown_three_at_most_and_none_is_said():
    following = evidence(day(0), fits=tuple(Fit(R1, 4, 4) for _ in range(5)))
    loose = evidence(day(40000))

    out = rendered(az.plan([following, loose], CAT, [], NOW), CAT, [following, loose])

    assert f"vehicle {following.vehicle}: 0 positions, 1 place; follows A to D, A to D, A to D and 2 more" in out
    assert f"vehicle {loose.vehicle}: 0 positions, 1 place; follows no catalogue route" in out


def test_counts_are_plural_except_for_one():
    assert [_n(n, "zone") for n in (0, 1, 2)] == ["0 zones", "1 zone", "2 zones"]


def test_load_reports_the_totals_and_that_retired_rows_come_back_on_reload():
    class Catalogues:
        async def load(self, cat: Catalogue) -> Loaded:
            return Loaded(3, 2, 4)

    out = io.StringIO()

    assert asyncio.run(load(Catalogue.parse(doc(), "test"), Catalogues(), out)) == 0
    assert out.getvalue() == (
        "stored catalogue test: 3 stages and 2 routes; retired 4 that the file no longer holds, and loading them "
        "again restores them\n"
    )


def test_a_load_names_each_value_it_stored_blank():
    class Catalogues:
        async def load(self, cat: Catalogue) -> Loaded:
            return Loaded(3, 1, 0)

    routes = [{"id": "r1", "name": "A to C", "stages": ["A", "B", "C"], "direction_id": 2}]
    out = io.StringIO()

    assert asyncio.run(load(Catalogue.parse(doc(data_date="2019", routes=routes), "test"), Catalogues(), out)) == 0
    assert out.getvalue().splitlines()[1:] == [
        "note: data_date '2019' is not a whole YYYY-MM-DD date, so it is stored blank",
        "note: 1 route's direction_id is not 0 or 1, so it is stored blank",
    ]


def test_check_reads_the_bundled_catalogue_without_a_key_and_stores_nothing(no_database, capsys):
    assert cli.main(["stages", "load", "--check"]) == 0

    out = capsys.readouterr().out
    assert out.startswith(f"catalogue {BUNDLED_KEY}: ") and out.endswith(
        "checked only, nothing was stored\n"
        "note: data_date '2019' is not a whole YYYY-MM-DD date, so it is stored blank\n"
    )
    assert "CC0" in out


def test_a_file_other_than_the_bundled_one_needs_a_key(no_database, catalogue_file, capsys):
    assert cli.main(["stages", "load", str(catalogue_file), "--check"]) == 1
    assert "a catalogue other than the bundled one needs --key" in capsys.readouterr().err

    assert cli.main(["stages", "load", str(catalogue_file), "--key", "test", "--check"]) == 0
    assert capsys.readouterr().out == (
        "catalogue test: 3 stages and 1 route, CC0-1.0, Digital Matatus; checked only, nothing was stored\n"
    )


def test_storing_without_an_actor_is_refused_before_the_database(no_database, catalogue_file, capsys):
    assert cli.main(["stages", "load", str(catalogue_file), "--key", "test"]) == 1
    assert "pass --actor with your staff user id, or --check" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("content", "key", "said"),
    [
        (None, "test", "is not a readable JSON catalogue"),
        ("{not json", "test", "is not a readable JSON catalogue"),
        (json.dumps(doc()), "Not_A_Key", "lowercase letters, digits or hyphens; nothing was stored"),
        (json.dumps(doc(license="")), "test", "the licence and the attribution are required; nothing was stored"),
    ],
)
def test_a_file_that_cannot_be_used_is_named_and_nothing_is_stored(no_database, tmp_path, capsys, content, key, said):
    path = tmp_path / "stages.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    assert cli.main(["stages", "load", str(path), "--key", key, "--actor", str(uuid4())]) == 1
    err = capsys.readouterr().err
    assert said in err and err.endswith("nothing was stored\n")


@dataclass
class Connections:
    dsns: list[str] = field(default_factory=list)
    closed: int = 0

    def db(self):
        conns = self

        class Db:
            @staticmethod
            async def connect(dsn, **kw):
                conns.dsns.append(dsn)
                return Db()

            async def close(self):
                conns.closed += 1

        return Db


@pytest.fixture
def connections(monkeypatch) -> Connections:
    conns = Connections()
    monkeypatch.setattr(staff_cli, "Db", conns.db())
    monkeypatch.setattr(
        staff_cli,
        "settings",
        lambda: SimpleNamespace(
            db_api_dsn="api",
            db_api_statement_timeout_ms=1,
            db_worker_dsn="worker",
            db_worker_statement_timeout_ms=1,
            environment="test",
            geocoder="none",
            geocoder_rate_per_second=1.0,
            geocoder_cache_ttl_seconds=60,
        ),
    )
    return conns


def test_zones_auto_runs_as_the_worker_and_a_refusal_reads_as_a_sentence(connections, monkeypatch, capsys):
    class Refused(Side):
        async def catalogue(self):
            raise Invalid("zone 7 bad", code="zones_invalid")

    monkeypatch.setattr(az, "PgAutoZones", lambda db: Refused([], {}))

    assert cli.main(["zones", "auto", "--tenant", str(TENANT), "--yes"]) == 1

    assert connections.dsns == ["worker"] and connections.closed == 1
    assert capsys.readouterr().err == "error: a built zone was not accepted; nothing was published (zones_invalid)\n"


def test_stages_load_runs_as_the_actor_on_the_api_connection(connections, monkeypatch, catalogue_file, capsys):
    actor, stored = uuid4(), []

    class Catalogues:
        def __init__(self, db, who):
            self.who = who

        async def load(self, cat):
            stored.append((self.who, cat.key))
            return Loaded(3, 1, 0)

    monkeypatch.setattr(zones_cli, "PgCatalogues", Catalogues)

    assert cli.main(["stages", "load", str(catalogue_file), "--key", "test", "--actor", str(actor)]) == 0

    assert connections.dsns == ["api"] and stored == [(actor, "test")]
    assert capsys.readouterr().out.startswith("stored catalogue test: 3 stages and 1 route; retired 0 that the file")


def test_every_hint_the_publish_and_the_load_can_raise_has_a_sentence():
    publish = ("zones_invalid", "night_invalid", "vehicle_not_found", "zone_set_empty", "main_zone_required")
    stored = ("catalogue_invalid", "stages_invalid", "routes_invalid")

    assert set(publish) | set(stored) <= set(REFUSALS)
    assert all(REFUSALS[c].endswith("nothing was published") for c in publish[:3])
    assert all(REFUSALS[c].endswith("nothing was stored") for c in stored)
    assert staff_cli.refusal(Invalid("x", code="main_zone_required"), REFUSALS) == (
        "no zone is a terminus, in the plan or the owner's own, and a set needs one (main_zone_required)"
    )
