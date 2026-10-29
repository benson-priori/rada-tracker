import json
from pathlib import Path

VECTORS = json.loads((Path(__file__).parent / "vectors" / "damm.json").read_text(encoding="utf-8"))


async def test_the_database_check_digit_matches_the_shared_vectors(admin):
    pairs = VECTORS["anchor"] + VECTORS["every_cell"]
    rows = await admin.fetch(
        "select b, billing.damm_digit(b)::text as d from unnest($1::text[]) b", [body for body, _ in pairs]
    )
    assert {r["b"]: r["d"] for r in rows} == dict(pairs)


async def test_the_database_accepts_and_refuses_the_same_account_numbers_as_the_adapter(admin):
    numbers = VECTORS["accounts"] + VECTORS["invalid"] + VECTORS["refused"]
    rows = await admin.fetch("select n, billing.damm_ok(n) as ok from unnest($1::text[]) n", numbers)
    ok = {r["n"]: r["ok"] for r in rows}
    assert all(ok[n] for n in VECTORS["accounts"])
    assert not any(ok[n] for n in VECTORS["invalid"] + VECTORS["refused"])
