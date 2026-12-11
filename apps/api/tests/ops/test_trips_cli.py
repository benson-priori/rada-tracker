"""`radactl trips back-fill`: without --yes it says what it would queue and never reaches the database; with --yes it
queues as the actor on the API connection, says how many vehicle-days, and a refusal reads as a sentence. `trips
go-live` reads the fleet's history without --yes and adds a change from the start of the operating day with it, and
with --rebuild adds it from a day begun and says how many vehicle-days it queued."""

import io
from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from rada.core.errors import Conflict, Forbidden, Invalid, NotFound
from rada.ops import cli, staff_cli, trips_cli
from rada.ops.trips_cli import ENGINE_REFUSALS, GO_LIVE_REFUSALS, REFUSALS
from rada.trips.models import RulesAdoption
from rada.trips.store import TripsStore
from tests.contract import RecordingDb

ACTOR, TENANT = uuid4(), uuid4()


class Db:
    dsns: list[str] = []
    closed = 0

    @classmethod
    async def connect(cls, dsn, **kw):
        cls.dsns.append(dsn)
        return cls()

    async def close(self):
        type(self).closed += 1


@pytest.fixture
def no_database(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a preview must never reach the database")

    monkeypatch.setattr(trips_cli, "run", refuse)


class Calls(list):
    rows: int = 0
    refuse: Exception | None = None
    adoptions: list = []


@pytest.fixture
def queued(monkeypatch) -> Calls:
    calls = Calls()
    monkeypatch.setattr(Db, "dsns", [])
    monkeypatch.setattr(Db, "closed", 0)
    monkeypatch.setattr(staff_cli, "Db", Db)
    monkeypatch.setattr(
        staff_cli,
        "settings",
        lambda: SimpleNamespace(
            db_api_dsn="api", db_api_statement_timeout_ms=1, db_worker_dsn="worker", db_worker_statement_timeout_ms=1
        ),
    )

    class Store:
        def __init__(self, db):
            self.db = db

        async def rerun_back_fill(self, actor, days):
            calls.append((actor, days))
            if calls.refuse is not None:
                raise calls.refuse
            return calls.rows

        async def engine_version_set(self, actor, tenant, version):
            calls.append((actor, tenant, version))
            if calls.refuse is not None:
                raise calls.refuse
            return version

        async def rules_adoptions(self, actor, tenant):
            calls.append(("history", actor, tenant))
            return calls.adoptions

        async def rules_adopt(self, actor, tenant, proposal, live_from):
            calls.append((actor, tenant, proposal, live_from))
            if calls.refuse is not None:
                raise calls.refuse
            return adoption(proposal, live_from)

        async def rules_adopt_back(self, actor, tenant, proposal, live_from):
            calls.append(("back", actor, tenant, proposal, live_from))
            if calls.refuse is not None:
                raise calls.refuse
            return adoption(proposal, live_from), calls.rows

    monkeypatch.setattr(trips_cli, "TripsStore", Store)
    return calls


def back_fill(*extra: str) -> int:
    return cli.main(["trips", "back-fill", "--actor", str(ACTOR), *extra])


def engine(*extra: str) -> int:
    return cli.main(["trips", "engine", "--actor", str(ACTOR), "--tenant", str(TENANT), *extra])


def go_live(*extra: str) -> int:
    return cli.main(["trips", "go-live", "--actor", str(ACTOR), "--tenant", str(TENANT), *extra])


DAY = date(2026, 12, 14)
START = datetime(2026, 12, 14, tzinfo=UTC)
SET_AT = datetime(2026, 12, 9, 10, 12, tzinfo=UTC)


def adoption(proposal, live_from=START):
    return RulesAdoption(1, TENANT, proposal, live_from, ACTOR, SET_AT)


def test_without_yes_it_says_what_it_would_queue_and_queues_nothing(no_database, capsys):
    assert back_fill() == 0

    assert capsys.readouterr().out == (
        "queues the last 28 operating days, today's included, of every active vehicle with a tracker on them, for "
        "the worker's re-run job to rebuild under the thresholds in force\npreview only, nothing was queued: --yes "
        "queues them\n"
    )


def test_with_yes_it_queues_as_the_actor_on_the_api_connection_and_counts_the_vehicle_days(queued, capsys):
    queued.rows = 56

    assert back_fill("--yes") == 0

    assert (queued, Db.dsns, Db.closed) == ([(ACTOR, 28)], ["api"], 1)
    assert capsys.readouterr().out == (
        "queued 56 vehicle-days over the last 28 operating days; the worker's re-run job rebuilds them in turn and "
        "logs each as trips.rerun_applied\n"
    )


def test_one_day_and_one_vehicle_day_are_said_in_the_singular(queued, capsys):
    queued.rows = 1

    assert back_fill("--days", "1", "--yes") == 0

    assert queued == [(ACTOR, 1)]
    assert capsys.readouterr().out.startswith("queued 1 vehicle-day over the last operating day;")


@pytest.mark.parametrize(
    ("refuse", "said"),
    [
        (Invalid("x", code="days_invalid"), "--days is 1 to 60; nothing was queued (days_invalid)"),
        (
            Forbidden("x", code="permission_denied"),
            "the --actor may not re-run trips; that needs engine_thresholds, which super holds (permission_denied)",
        ),
    ],
)
def test_a_refusal_reads_as_a_sentence_and_fails(queued, capsys, refuse, said):
    queued.refuse = refuse

    assert back_fill("--days", "61", "--yes") == 1

    assert capsys.readouterr().err == f"error: {said}\n"
    assert set(REFUSALS) >= {"actor_unknown", "actor_disabled", "not_staff", "permission_denied", "days_invalid"}


def test_without_yes_the_engine_switch_says_what_it_would_change_and_moves_nothing(no_database, capsys):
    assert engine("--version", "3") == 0

    assert capsys.readouterr().out == (
        f"moves tenant {TENANT} to engine version 3 from the worker's next pass; trips already built stay as they "
        "are\npreview only, nothing was moved: --yes moves it\n"
    )


def test_with_yes_the_engine_switch_moves_the_tenant_as_the_actor_on_the_api_connection(queued, capsys):
    assert engine("--version", "3", "--yes") == 0

    assert (queued, Db.dsns, Db.closed) == ([(ACTOR, TENANT, 3)], ["api"], 1)
    assert capsys.readouterr().out == f"tenant {TENANT} is on engine version 3 from the worker's next pass\n"


@pytest.mark.parametrize(
    ("refuse", "said"),
    [
        (
            Invalid("x", code="engine_version_invalid"),
            "--version is 2 or 3; nothing was moved (engine_version_invalid)",
        ),
        (NotFound("x", code="tenant_not_found"), "no such tenant; nothing was moved (tenant_not_found)"),
        (
            Forbidden("x", code="permission_denied"),
            "the --actor may not move a tenant; that needs engine_thresholds, which super holds (permission_denied)",
        ),
    ],
)
def test_a_refused_engine_switch_reads_as_a_sentence_and_fails(queued, capsys, refuse, said):
    queued.refuse = refuse

    assert engine("--version", "4", "--yes") == 1

    assert capsys.readouterr().err == f"error: {said}\n"
    assert set(ENGINE_REFUSALS) >= {"actor_unknown", "actor_disabled", "not_staff", "permission_denied"}


def test_without_yes_go_live_shows_a_fleet_with_no_history_and_what_it_would_add(queued, capsys):
    assert go_live("--proposal", "3", "--from", "2026-12-14") == 0

    assert (queued, Db.dsns, Db.closed) == ([("history", ACTOR, TENANT)], ["api"], 1)
    assert capsys.readouterr().out == (
        "no change yet: the rules in force build this fleet's trips\n"
        f"would build tenant {TENANT}'s trips by proposal 3 from the start of operating day 2026-12-14 (03:00 "
        "Nairobi); days before keep the rules they were built by\npreview only, nothing was changed: --yes sets it\n"
    )


def test_without_yes_go_live_lists_the_history_latest_first(queued, capsys):
    queued.adoptions = [adoption(None, datetime(2026, 12, 20, tzinfo=UTC)), adoption(3)]

    assert go_live("--off", "--from", "2026-12-21") == 0

    out = capsys.readouterr().out
    assert out.startswith(
        "changes so far, the latest first:\n"
        f"  the rules in force from 2026-12-20 00:00 UTC, set 2026-12-09 10:12 UTC by {ACTOR}\n"
        f"  proposal 3 from 2026-12-14 00:00 UTC, set 2026-12-09 10:12 UTC by {ACTOR}\n"
        f"would build tenant {TENANT}'s trips by the rules in force from the start of operating day 2026-12-21"
    )


@pytest.mark.parametrize(("which", "proposal"), [(["--proposal", "3"], 3), (["--off"], None)])
def test_with_yes_go_live_adds_the_change_at_the_start_of_the_operating_day(queued, capsys, which, proposal):
    assert go_live(*which, "--from", "2026-12-14", "--yes") == 0

    assert (queued, Db.dsns, Db.closed) == ([(ACTOR, TENANT, proposal, START)], ["api"], 1)
    rules = "the rules in force" if proposal is None else "proposal 3"
    assert capsys.readouterr().out == (
        f"tenant {TENANT}'s trips are built by {rules} from the start of operating day 2026-12-14 (03:00 Nairobi); "
        "the engine is unchanged and nothing was rebuilt\n"
    )


@pytest.mark.parametrize("which", [[], ["--proposal", "3", "--off"]])
def test_go_live_takes_exactly_one_of_a_proposal_or_off(no_database, which):
    with pytest.raises(SystemExit):
        go_live(*which, "--from", "2026-12-14")


@pytest.mark.parametrize(
    ("refuse", "said"),
    [
        (
            Conflict("x", code="rules_engine_mismatch"),
            "the proposal is for another engine than the one building this fleet's trips, and this never changes "
            "the engine; nothing was changed (rules_engine_mismatch)",
        ),
        (
            Invalid("x", code="rules_live_from_invalid"),
            "--from must be an operating day that has not started yet, or with --rebuild one that has, within the "
            "last 90; nothing was changed (rules_live_from_invalid)",
        ),
        (
            NotFound("x", code="rules_proposal_unknown"),
            "no such proposal; nothing was changed (rules_proposal_unknown)",
        ),
        (NotFound("x", code="tenant_not_found"), "no such tenant; nothing was changed (tenant_not_found)"),
    ],
)
def test_a_refused_go_live_reads_as_a_sentence_and_fails(queued, capsys, refuse, said):
    queued.refuse = refuse

    assert go_live("--proposal", "3", "--from", "2026-12-14", "--yes") == 1

    assert capsys.readouterr().err == f"error: {said}\n"
    assert set(GO_LIVE_REFUSALS) >= {"actor_unknown", "actor_disabled", "not_staff", "permission_denied"}


def test_without_yes_go_live_rebuild_shows_the_history_and_what_it_would_queue(queued, capsys):
    queued.adoptions = [adoption(3, datetime(2026, 12, 12, tzinfo=UTC))]

    assert go_live("--proposal", "3", "--from", "2026-10-17", "--rebuild") == 0

    assert (queued, Db.dsns, Db.closed) == ([("history", ACTOR, TENANT)], ["api"], 1)
    assert capsys.readouterr().out == (
        "changes so far, the latest first:\n"
        f"  proposal 3 from 2026-12-12 00:00 UTC, set 2026-12-09 10:12 UTC by {ACTOR}\n"
        f"would build tenant {TENANT}'s trips by proposal 3 from the start of operating day 2026-10-17 (03:00 "
        "Nairobi) and queue every day since, today's included, of each of its vehicles to be rebuilt by it; a later "
        "change still wins from its own day\npreview only, nothing was changed or queued: --yes sets it and queues "
        "them\n"
    )


@pytest.mark.parametrize(
    ("which", "proposal", "rows", "said"),
    [(["--proposal", "3"], 3, 280, "280 vehicle-days"), (["--off"], None, 1, "1 vehicle-day")],
)
def test_with_yes_go_live_rebuild_adds_the_change_and_says_what_it_queued(queued, capsys, which, proposal, rows, said):
    queued.rows = rows

    assert go_live(*which, "--from", "2026-10-17", "--rebuild", "--yes") == 0

    assert (queued, Db.dsns, Db.closed) == ([("back", ACTOR, TENANT, proposal, OCT_17)], ["api"], 1)
    rules = "the rules in force" if proposal is None else "proposal 3"
    assert capsys.readouterr().out == (
        f"tenant {TENANT}'s trips are built by {rules} from the start of operating day 2026-10-17 (03:00 Nairobi); "
        f"queued {said} for the worker's re-run job to rebuild by it, each logged as trips.rerun_applied; the engine "
        "is unchanged\n"
    )


def test_a_refused_go_live_rebuild_reads_as_a_sentence_and_fails(queued, capsys):
    queued.refuse = Invalid("x", code="rules_live_from_invalid")

    assert go_live("--proposal", "3", "--from", "2026-12-14", "--rebuild", "--yes") == 1

    assert queued == [("back", ACTOR, TENANT, 3, START)]
    assert "with --rebuild one that has, within the last 90" in capsys.readouterr().err


OCT_17 = datetime(2026, 10, 17, tzinfo=UTC)


def adoption_row(proposal):
    return {
        "id": 1,
        "tenant_id": TENANT,
        "proposal_version": proposal,
        "live_from": START,
        "set_by": ACTOR,
        "set_at": SET_AT,
    }


async def test_go_live_calls_the_published_procedures_as_the_api():
    db = RecordingDb(
        "rada_api",
        {"trips.rules_adoptions_for": [adoption_row(3)], "trips.rules_adopt": [adoption_row(None)]},
    )
    out = io.StringIO()
    await trips_cli.go_live(TripsStore(db), ACTOR, TENANT, 3, DAY, False, out)
    await trips_cli.go_live(TripsStore(db), ACTOR, TENANT, None, DAY, True, out)

    assert db.calls == [
        ("trips.rules_adoptions_for", (ACTOR, TENANT)),
        ("trips.rules_adopt", (ACTOR, TENANT, None, START)),
    ]


async def test_go_live_rebuild_calls_the_published_procedure_as_the_api():
    db = RecordingDb("rada_api", {"trips.rules_adopt_back": [{**adoption_row(3), "queued": 280}]})
    out = io.StringIO()
    await trips_cli.go_live_rebuild(TripsStore(db), ACTOR, TENANT, 3, date(2026, 10, 17), True, out)

    assert db.calls == [("trips.rules_adopt_back", (ACTOR, TENANT, 3, OCT_17))]
    assert "queued 280 vehicle-days" in out.getvalue()
