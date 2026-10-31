"""The legacy import on a synthetic records.jsonl built here; real positions never enter the repository."""

import argparse
import asyncio
import gzip
import io
import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from rada.core.errors import Conflict, Forbidden
from rada.ops import legacy as lg, legacy_cli
from rada.ops.cli import main
from rada.ops.legacy_cli import add_legacy_commands, render
from rada.ops.legacy_pg import PgLegacy
from rada.ops.staff_cli import refusal
from tests.contract import RecordingDb, grants

IMEI_A, IMEI_B = "354000000000001", "354000000000002"
ACTOR, VEHICLE = "00000000-0000-4000-8000-0000000000aa", "00000000-0000-4000-8000-0000000000bb"
NOW = datetime(2026, 10, 31, 9, 0, tzinfo=UTC)
START = datetime(2026, 10, 20, 23, 50, tzinfo=UTC)
HOME, WORK = (-1.30, 36.80), (-1.25, 36.90)


def line(imei=IMEI_A, t=START, lat=HOME[0], lon=HOME[1], speed=0, slim=True, **extra) -> str:
    rec = {
        "imei": imei,
        "received": (t + timedelta(seconds=2)).isoformat(),
        "time": t.isoformat(),
        "lat": lat,
        "lon": lon,
        "sats": 9,
        "speed": speed,
        "angle": 90,
        "alt": None,
        "event_io": 0,
        "io": {"239": int(speed > 0), "16": 1000},
    }
    if not slim:
        rec |= {"priority": 0, "alt": 1660, "peer": "10.0.0.1:1", "io": {"239": 0, "240": 1, "66": 12450, "16": 1000}}
    return json.dumps(rec | extra) + "\n"


def track(imei=IMEI_A, start=START, n=30, step=60) -> list[str]:
    return [line(imei, start + timedelta(seconds=step * i)) for i in range(n)]


def parsed(lines):
    return lg.parse_all(lines, NOW)


def test_every_line_is_imported_duplicate_rejected_or_past_the_seam():
    lines = track(n=30) + track(n=5) + [line(lat=95), "{torn", line(imei="x"), line(t=NOW + timedelta(hours=1))]
    seam = START + timedelta(minutes=25)
    p = lg.plan(parsed(lines), {IMEI_A: seam})
    t = p.totals(IMEI_A)
    assert (t.legacy, t.pending, t.duplicates, t.rejects, t.past_seam) == (37, 25, 5, 2, 5)
    assert p.unreadable == 2 and p.balanced
    s = p.seams[IMEI_A]
    assert s.last_legacy == START + timedelta(minutes=24) and s.gap_s == 60


def test_batches_never_cross_a_utc_day_and_hold_at_most_1000():
    p = lg.plan(parsed(track(n=2100, step=1)), {})
    sizes = [(b[0].day, len(b)) for b in p.batches[IMEI_A]]
    assert all(n <= lg.BATCH_MAX for _, n in sizes)
    assert all(len({r.day for r in b}) == 1 for b in p.batches[IMEI_A])
    assert sum(n for _, n in sizes) == 2100 and len({d for d, _ in sizes}) == 2


def test_full_and_slim_lines_and_gzip_archives_are_read(tmp_path):
    live, old = tmp_path / "records.jsonl", tmp_path / "records.jsonl-20261020.gz"
    live.write_text("".join(track(n=3)) + "\n")
    with gzip.open(old, "wt", encoding="utf-8") as f:
        f.write(line(t=START - timedelta(days=1), slim=False))
    recs = parsed(lg.read_lines([live, old])).records[IMEI_A]
    assert len(recs) == 4 and recs[0].priority == 0 and recs[0].alt == 1660 and recs[1].priority is None
    assert recs[0].as_record()["io"] == {"239": 0, "240": 1, "66": 12450, "16": 1000}


class Rada:
    def __init__(self, first=None):
        self.first, self.stored, self.links = first or {}, set(), []

    async def seam(self, imei):
        return self.first.get(imei)

    async def import_batch(self, imei, records):
        assert len(records) <= lg.BATCH_MAX
        keys = [(imei, r["time"], r["lat"], r["lon"], json.dumps(r["io"], sort_keys=True)) for r in records]
        fresh = [k for k in keys if k not in self.stored]
        self.stored |= set(keys)
        return len(fresh), len(keys) - len(fresh), 0

    async def day_counts(self, imei):
        days = Counter(datetime.fromisoformat(k[1]).date() for k in self.stored if k[0] == imei)
        return {d: lg.InRada(n, 0) for d, n in days.items()}

    async def backdate_link(self, vehicle, imei, start, end, commissioned_at):
        self.links.append((vehicle, imei, start, end, commissioned_at))
        return UUID(int=7)


def test_a_rerun_imports_nothing_and_still_balances():
    rada, lines = Rada(), track(n=40) + track(IMEI_B, n=10)
    first = lg.plan(parsed(lines), {})
    asyncio.run(lg.run_import(first, rada))
    again = lg.plan(parsed(lines), {})
    asyncio.run(lg.run_import(again, rada))
    assert first.totals().imported == 50 and again.totals().imported == 0
    assert again.totals().duplicates == 50 and first.balanced and again.balanced
    assert all(d.pending == 0 for d in again.days.values())


def test_counts_that_do_not_add_up_stop_the_import():
    class Liar(Rada):
        async def import_batch(self, imei, records):
            return len(records), 1, 0

    with pytest.raises(RuntimeError, match="do not match"):
        asyncio.run(lg.run_import(lg.plan(parsed(track(n=3)), {}), Liar()))


def test_the_install_guess_is_the_first_ten_records_in_a_row_at_road_speed():
    bench = [line(t=START + timedelta(seconds=30 * i), speed=0 if i == 9 else 30) for i in range(20)]
    road_at = START + timedelta(hours=2)
    road = [line(t=road_at + timedelta(seconds=30 * i), speed=20) for i in range(10)]
    assert lg.first_drive(parsed(bench[:10]).records[IMEI_A]) is None
    assert lg.first_drive(parsed(bench[:10] + road).records[IMEI_A]) == road_at
    assert lg.first_drive(parsed(bench + road).records[IMEI_A]) == START + timedelta(seconds=300)


def test_zones_come_from_where_the_vehicle_dwells():
    lines, t = [], START
    for _ in range(3):
        for place, n in ((HOME, 40), (WORK, 20)):
            lines += [line(t=t + timedelta(minutes=i), lat=place[0], lon=place[1]) for i in range(n)]
            t += timedelta(minutes=n)
    places = lg.suggest_zones(parsed(lines).records[IMEI_A], k=2)
    assert [(round(p.lat, 2), round(p.lon, 2)) for p in places] == [HOME, WORK]
    assert [round(p.still_s / 60) for p in places] == [3 * 40, 3 * 20 - 1], "the very last fix has no time after it"
    assert all(p.days == 1 for p in places)


def test_the_allowed_table_is_read_from_a_copy_of_fmb_db(tmp_path):
    db = tmp_path / "fmb.db"
    with sqlite3.connect(db) as con:
        con.execute("create table allowed (imei text, plate text, added_at text, commissioned_at text)")
        con.execute("insert into allowed values (?, 'TEST', ?, ?)", (IMEI_A, START.isoformat(), NOW.isoformat()))
    assert lg.read_allowed(db)[IMEI_A] == lg.Allowed("TEST", START, NOW)


def test_the_report_names_the_seam_and_says_when_it_balances():
    p = lg.plan(parsed(track(n=10)), {IMEI_A: START + timedelta(minutes=8)})
    out = io.StringIO()
    render(p, {}, True, out)
    text = out.getvalue()
    assert "2026-10-20 23:57:00" in text and "2026-10-20 23:58:00" in text and "     60" in text
    assert "dry run, nothing written; every legacy line is accounted for" in text


def test_the_dry_run_writes_nothing_and_the_writes_need_a_super_and_rada_s_seam(tmp_path, capsys):
    f = tmp_path / "records.jsonl"
    f.write_text("".join(track(n=5)))
    seam = f"{IMEI_A}=2026-10-20T23:53:00+00:00"
    assert main(["legacy", "import", str(f), "--dry-run", "--seam", seam]) == 0
    assert "every legacy line is accounted for" in capsys.readouterr().out
    for argv in (["import", str(f)], ["report", str(f)], ["link", str(f), "--imei", IMEI_A, "--vehicle", VEHICLE]):
        assert main(["legacy", *argv]) == 1
        assert "pass --actor" in capsys.readouterr().err
    assert main(["legacy", "import", str(f), "--actor", ACTOR, "--seam", seam]) == 1
    assert "--seam is for --dry-run only" in capsys.readouterr().err
    assert "needs legacy_import" in refusal(Forbidden(code="permission_denied"), legacy_cli.REFUSALS)


def cli(*argv):
    p = argparse.ArgumentParser()
    add_legacy_commands(p.add_subparsers(dest="group"), {})
    return p.parse_args(["legacy", *argv, "--actor", ACTOR])


def records_file(tmp_path, lines):
    f = tmp_path / "records.jsonl"
    f.write_text("".join(lines))
    return str(f)


def test_the_import_takes_each_seam_from_rada_and_a_rerun_stores_nothing(tmp_path):
    f = records_file(tmp_path, track(n=10) + track(n=3))
    rada = Rada({IMEI_A: START + timedelta(minutes=8)})
    for _ in range(2):
        out, err = io.StringIO(), io.StringIO()
        assert asyncio.run(legacy_cli.import_into(cli("import", f), rada, out, err)) == 0
        assert len(rada.stored) == 8 and "imported; every legacy line is accounted for" in out.getvalue()
    assert "storing 8 legacy records for 354000000000001 in 1 batches" in err.getvalue()


def test_an_import_that_stops_says_how_many_were_not_sent(tmp_path):
    class Down(Rada):
        async def import_batch(self, imei, records):
            if self.stored:
                raise RuntimeError("down")
            return await super().import_batch(imei, records)

    out = io.StringIO()
    with pytest.raises(RuntimeError, match="down"):
        asyncio.run(legacy_cli.import_into(cli("import", records_file(tmp_path, track(n=2100, step=1))), Down(), out))
    assert "imported; 1500 records were not sent; run it again to finish" in out.getvalue()


def test_the_report_proves_each_day_and_names_what_is_missing(tmp_path):
    f, rada = records_file(tmp_path, track(n=10) + track(n=2)), Rada()
    asyncio.run(legacy_cli.import_into(cli("import", f), rada, io.StringIO(), io.StringIO()))
    out = io.StringIO()
    assert asyncio.run(legacy_cli.report(cli("report", f), rada, out)) == 0
    assert (
        "every distinct legacy record before the seam is in Rada; the other lines are 2 retransmits" in out.getvalue()
    )
    assert f"on 1 days: {IMEI_A} {START.date()} (10 records); check the vehicle was parked then" in out.getvalue()
    rada.stored.pop()
    rada.stored.add((IMEI_A, (START - timedelta(days=2)).isoformat(), 0.0, 0.0, "{}"))
    out = io.StringIO()
    assert asyncio.run(legacy_cli.report(cli("report", f), rada, out)) == 1
    assert "NOT PROVEN on 2 days: missing from Rada 1, legacy rows the files do not hold 1" in out.getvalue()


def test_link_states_the_install_time_and_writes_only_with_yes(tmp_path):
    bench = [line(t=START + timedelta(seconds=30 * i)) for i in range(10)]
    road_at = START + timedelta(hours=2)
    road = [line(t=road_at + timedelta(seconds=30 * i), speed=40) for i in range(10)]
    f, rada = records_file(tmp_path, bench + road), Rada({IMEI_A: road_at + timedelta(hours=1)})
    out = io.StringIO()
    assert asyncio.run(legacy_cli.link(cli("link", f, "--imei", IMEI_A, "--vehicle", VEHICLE), rada, out)) == 1
    said = out.getvalue()
    assert "from 2026-10-21 01:50:00 UTC (the inferred install time" in said and "moving its current link back" in said
    assert "nothing written" in said and rada.links == []
    closed = cli("link", f, "--imei", IMEI_A, "--vehicle", VEHICLE, "--to", "--commissioned", NOW.isoformat(), "--yes")
    assert asyncio.run(legacy_cli.link(closed, rada, io.StringIO())) == 0
    assert rada.links == [(UUID(VEHICLE), IMEI_A, road_at, road_at + timedelta(seconds=271), NOW)]
    assert (
        "live trips carry on from the current link's start; run `radactl zones auto --yes`, then `legacy replay`"
        in said
    )

    async def already(*_):
        raise Conflict(code="already_backdated")

    rada.backdate_link, again = already, io.StringIO()
    assert asyncio.run(legacy_cli.link(closed, rada, again)) == 0
    assert "already done" in again.getvalue()


class Db:
    def __init__(self):
        self.calls = []

    async def call_value(self, fn, *args):
        self.calls.append((fn, *args))

    async def call_one(self, fn, *args):
        self.calls.append((fn, *args))
        return {"inserted": 2, "duplicates": 1, "rejected": 0}

    async def call(self, fn, *args):
        self.calls.append((fn, *args))
        return [{"day": START.date(), "legacy": 3, "native": 1}]


def test_the_adapter_calls_each_procedure_as_the_actor():
    db, actor = Db(), UUID(ACTOR)
    rada = PgLegacy(db, actor)
    recs = [r.as_record() for r in parsed(track(n=3)).records[IMEI_A]]
    assert asyncio.run(rada.import_batch(IMEI_A, recs)) == (2, 1, 0)
    assert asyncio.run(rada.day_counts(IMEI_A)) == {START.date(): lg.InRada(3, 1)}
    asyncio.run(rada.seam(IMEI_A))
    asyncio.run(rada.backdate_link(UUID(VEHICLE), IMEI_A, START, None, NOW))
    assert [c[:3] for c in db.calls] == [
        ("telemetry.legacy_import_batch", actor, IMEI_A),
        ("telemetry.legacy_day_counts", actor, IMEI_A),
        ("telemetry.legacy_seam", actor, IMEI_A),
        ("fleet.legacy_backdate_link", actor, UUID(VEHICLE)),
    ]
    assert json.loads(db.calls[0][3]) == recs and db.calls[3][3:] == (IMEI_A, START, None, NOW)


async def test_every_legacy_call_is_on_the_contract_and_every_legacy_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    rada = PgLegacy(db, UUID(ACTOR))
    await rada.seam(IMEI_A)
    await rada.import_batch(IMEI_A, [r.as_record() for r in parsed(track(n=3)).records[IMEI_A]])
    await rada.day_counts(IMEI_A)
    await rada.backdate_link(UUID(VEHICLE), IMEI_A, START, None, None)
    legacy = {fn for (fn, _), roles in grants().items() if ".legacy_" in fn and "rada_api" in roles}
    assert {fn for fn, _ in db.calls} == legacy
