import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from rada.core.records import field_names, from_row, from_row_or_none, from_rows, jsonb


@dataclass(frozen=True)
class Shape:
    id: int
    name: str | None
    payload: dict[str, Any]
    via: list[str] | None
    note: str


def test_from_row_decodes_json_columns_only():
    row = {"id": 1, "name": None, "payload": '{"a": 1}', "via": '["x", "y"]', "note": '{"not": "json"}', "extra": 9}
    s = from_row(Shape, row)
    assert s == Shape(1, None, {"a": 1}, ["x", "y"], '{"not": "json"}')


def test_from_row_keeps_already_decoded_json():
    assert from_row(Shape, {"id": 1, "name": "n", "payload": {"a": 1}, "via": None, "note": ""}).payload == {"a": 1}


def test_a_missing_column_fails_loudly():
    with pytest.raises(KeyError):
        from_row(Shape, {"id": 1, "name": "n", "payload": "{}", "via": None})


def test_an_all_null_composite_is_none():
    assert from_row_or_none(Shape, {"id": None, "name": None, "payload": None, "via": None, "note": None}) is None
    assert from_row_or_none(Shape, None) is None
    assert from_row_or_none(Shape, {"id": 2, "name": None, "payload": "{}", "via": None, "note": ""}).id == 2


def test_from_rows_and_field_order():
    assert from_rows(Shape, []) == []
    assert field_names(Shape) == ("id", "name", "payload", "via", "note")


def test_field_names_refuses_a_non_dataclass():
    with pytest.raises(TypeError):
        field_names(dict)


@dataclass(frozen=True)
class Filter:
    status: str | None = None
    since: datetime | None = None
    tenant: UUID | None = None
    limit: int | None = None


def test_jsonb_drops_unset_keys_so_the_procedure_default_applies():
    assert jsonb(None) == "{}"
    assert jsonb(Filter()) == "{}"
    tenant = UUID("00000000-0000-4000-8000-000000000009")
    out = json.loads(jsonb(Filter(status="open", since=datetime(2026, 10, 23, 5, tzinfo=UTC), tenant=tenant, limit=0)))
    assert out == {"status": "open", "since": "2026-10-23T05:00:00+00:00", "tenant": str(tenant), "limit": 0}


def test_jsonb_merges_keywords_over_a_mapping():
    assert json.loads(jsonb({"a": 1, "b": None}, b=2)) == {"a": 1, "b": 2}


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_jsonb_refuses_a_number_json_cannot_carry(bad):
    with pytest.raises(ValueError, match="JSON"):
        jsonb(accuracy_m=bad)
