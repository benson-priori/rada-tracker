from pathlib import Path

from rada.core.settings import ROOT
from rada.ops.migrate import check_sql_order, migrations, repeatables

DB_DIR = ROOT / "db"


def tree(root: Path, files: dict[str, str]) -> list:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
    return [f for _, f in migrations(root)] + repeatables(root)


def sql_fn(name: str, body: str, language: str = "sql") -> str:
    return f"create or replace function {name}() returns int\nlanguage {language} stable\nas $$\n{body}\n$$;\n"


def test_a_sql_body_calling_a_later_file_is_named_with_its_line_and_callee(tmp_path):
    files = tree(
        tmp_path,
        {
            "procs/billing/010_a.sql": sql_fn("billing.a", "    select 1\n    + fleet.b()"),
            "procs/fleet/010_b.sql": sql_fn("fleet.b", "    select 2"),
        },
    )
    assert check_sql_order(files) == [
        "procs/billing/010_a.sql:5: billing.a (language sql) calls fleet.b, created later at procs/fleet/010_b.sql:1"
    ]


def test_plpgsql_may_call_anything(tmp_path):
    files = tree(
        tmp_path,
        {
            "procs/billing/010_a.sql": sql_fn("billing.a", "begin return fleet.b(); end", "plpgsql"),
            "procs/fleet/010_b.sql": sql_fn("fleet.b", "    select 2"),
        },
    )
    assert check_sql_order(files) == []


def test_migrations_and_core_come_first(tmp_path):
    files = tree(
        tmp_path,
        {
            "migrations/0001_base.sql": "create schema app;\n" + sql_fn("app.day", "    select 1"),
            "procs/app/010_a.sql": sql_fn("app.a", "    select app.day() + core.now_ms()"),
            "procs/core/090_now.sql": sql_fn("core.now_ms", "    select 1"),
        },
    )
    assert check_sql_order(files) == []


def test_within_a_file_the_order_counts(tmp_path):
    files = tree(
        tmp_path,
        {
            "procs/app/010_a.sql": sql_fn("app.a", "    select app.b()")
            + sql_fn("app.b", "    select 1")
            + sql_fn("app.c", "    select app.b()"),
        },
    )
    assert check_sql_order(files) == [
        "procs/app/010_a.sql:4: app.a (language sql) calls app.b, created later at procs/app/010_a.sql:6"
    ]


def test_comments_strings_unknown_names_and_the_language_after_the_body(tmp_path):
    late = "create function app.a() returns int as $f$\n    select app.z()\n$f$ language sql;\n"
    files = tree(
        tmp_path,
        {
            "procs/app/010_a.sql": sql_fn(
                "app.x", "    -- app.z() later\n    select length('app.z()') + pg_catalog.abs(1) + extensions.f()"
            )
            + late,
            "procs/app/020_z.sql": sql_fn("app.z", "    select 1"),
        },
    )
    assert check_sql_order(files) == [
        "procs/app/010_a.sql:8: app.a (language sql) calls app.z, created later at procs/app/020_z.sql:1"
    ]


def test_a_bare_call_resolves_through_the_functions_own_search_path(tmp_path):
    on_path = (
        "create or replace function app.a() returns int\nlanguage sql stable\nset search_path = pg_catalog, app\n"
        "as $$\n    select b() + count(1) + early()\n$$;\n"
    )
    files = tree(
        tmp_path,
        {
            "procs/app/005_early.sql": sql_fn("app.early", "    select 1"),
            "procs/app/010_a.sql": on_path + sql_fn("app.c", "    select b()"),
            "procs/app/020_b.sql": sql_fn("app.b", "    select 1"),
        },
    )
    assert check_sql_order(files) == [
        "procs/app/010_a.sql:5: app.a (language sql) calls app.b, created later at procs/app/020_b.sql:1"
    ]


def test_the_tree_builds_in_order():
    assert check_sql_order([f for _, f in migrations(DB_DIR)] + repeatables(DB_DIR)) == []
