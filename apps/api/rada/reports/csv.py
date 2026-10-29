"""The one CSV writer for exports. Text a spreadsheet would run as a formula gets a leading quote, numbers never do.
Callers stream `header()` (with the BOM Excel needs for UTF-8), then `rows()` per page."""

import csv
import io
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from rada.core.opday import NAIROBI

BOM = chr(0xFEFF)
FORMULA_LEADS = ("=", "+", "-", "@", "\t", "\r")


def cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool | float):
        raise TypeError(f"csv_unsupported_type: {type(value).__name__}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("csv_naive_datetime")
        return value.astimezone(NAIROBI).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str):
        return "'" + value if value.startswith(FORMULA_LEADS) else value
    raise TypeError(f"csv_unsupported_type: {type(value).__name__}")


def header(columns: Sequence[str]) -> str:
    return BOM + rows([columns])


def rows(values: Iterable[Sequence[object]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    for row in values:
        writer.writerow([cell(v) for v in row])
    return out.getvalue()
