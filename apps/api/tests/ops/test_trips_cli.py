"""`radactl trips back-fill`: without --yes it says what it would queue and never reaches the database; with --yes it
queues as the actor on the API connection, says how many vehicle-days, and a refusal reads as a sentence."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from rada.core.errors import Forbidden, Invalid, NotFound
from rada.ops import cli, staff_cli, trips_cli
from rada.ops.trips_cli import ENGINE_REFUSALS, REFUSALS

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

    monkeypatch.setattr(trips_cli, "TripsStore", Store)
    return calls


def back_fill(*extra: str) -> int:
    return cli.main(["trips", "back-fill", "--actor", str(ACTOR), *extra])


def engine(*extra: str) -> int:
    return cli.main(["trips", "engine", "--actor", str(ACTOR), "--tenant", str(TENANT), *extra])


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
