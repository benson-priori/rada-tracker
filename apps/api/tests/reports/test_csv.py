import csv as stdlib_csv
import io
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from rada.reports import csv

LEADS = ["=", "+", "-", "@", "\t", "\r"]


def parse(text: str) -> list[list[str]]:
    return list(stdlib_csv.reader(io.StringIO(text.removeprefix(csv.BOM), newline="")))


@pytest.mark.parametrize("lead", LEADS)
def test_text_starting_with_a_formula_lead_is_quoted_out(lead):
    assert csv.cell(lead + "1+1") == "'" + lead + "1+1"


@pytest.mark.parametrize(
    "text",
    [
        '=HYPERLINK("http://x.example","pay")',
        "-KDA 123A",
        "+254700000000",
        "@SUM(A1:A9)",
        "=cmd|' /C calc'!A0",
    ],
)
def test_a_plate_zone_or_reference_made_of_leads_survives_a_round_trip_as_text(text):
    assert parse(csv.rows([[text]])) == [["'" + text]]


@pytest.mark.parametrize("text", ["Kencom", "KDA 123A", "1+1=2", "a=b", "Zone @ CBD", ""])
def test_other_text_is_unchanged(text):
    assert csv.cell(text) == text


@pytest.mark.parametrize(("value", "text"), [(-5, "-5"), (0, "0"), (12500, "12500"), (Decimal("-12.50"), "-12.50")])
def test_numbers_are_never_prefixed(value, text):
    assert csv.cell(value) == text


def test_none_is_empty():
    assert csv.cell(None) == ""


def test_times_are_nairobi_wall_clock_and_naive_ones_are_refused():
    assert csv.cell(datetime(2026, 10, 15, 23, 59, 59, tzinfo=UTC)) == "2026-10-16 02:59:59"
    with pytest.raises(ValueError, match="csv_naive_datetime"):
        csv.cell(datetime(2026, 10, 15, 23, 59, 59))


def test_dates_and_ids_render_plainly():
    assert csv.cell(date(2026, 10, 15)) == "2026-10-15"
    some = UUID("6f1c2a5e-8d1b-4c3a-9e2f-0a1b2c3d4e5f")
    assert csv.cell(some) == str(some)


@pytest.mark.parametrize("value", [1.5, True, b"x", object()])
def test_floats_bools_and_unknown_types_are_refused(value):
    with pytest.raises(TypeError, match="csv_unsupported_type"):
        csv.cell(value)


def test_header_carries_the_bom_and_rows_end_in_crlf():
    text = csv.header(["day", "plate"]) + csv.rows([[date(2026, 10, 15), "KDA 123A"], [date(2026, 10, 16), None]])
    assert text.startswith(csv.BOM + "day,plate\r\n")
    assert text.endswith("\r\n")
    assert text.count("\r\n") == 3


def test_commas_quotes_and_line_breaks_are_quoted_per_rfc_4180():
    text = csv.rows([['Stage, "A"', "two\nlines", "x\ry"]])
    assert text == '"Stage, ""A""","two\nlines","x\ry"\r\n'
    assert parse(text) == [['Stage, "A"', "two\nlines", "x\ry"]]


def test_a_cr_lead_is_prefixed_and_still_quoted():
    assert parse(csv.rows([["\r=1+1"]])) == [["'\r=1+1"]]
