"""The offline contract harness must catch the mistakes it exists for, or every wrapper test built on it is vacuous."""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from tests.contract import (
    ContractViolation,
    RecordingDb,
    assert_arguments_line_up,
    composite_types,
    grants,
    signatures,
)


def test_the_published_surface_is_read():
    assert len(signatures()) > 150
    (sig,) = signatures()["fleet.vehicles_list"]
    assert (sig.required, len(sig.params)) == (2, 3)
    assert sig.types == ("uuid", "uuid", "jsonb")
    assert "rada_api" in grants()[("fleet.vehicles_list", sig.types)]
    assert composite_types()["fleet.vehicle_position_t"][-1] == "zone_name"


def test_every_grant_names_a_real_signature():
    sigs = signatures()
    orphans = [k for k in grants() if all(s.types != k[1] for s in sigs.get(k[0], ()))]
    assert orphans == []


async def test_an_unknown_procedure_is_refused():
    with pytest.raises(ContractViolation, match="not a published procedure"):
        await RecordingDb("rada_api").call("fleet.vehicle_teleport", uuid4())


async def test_a_wrong_argument_count_is_refused():
    with pytest.raises(ContractViolation, match=r"takes 2\.\.3"):
        await RecordingDb("rada_api").call("fleet.vehicles_list", uuid4())


async def test_a_dict_for_a_jsonb_parameter_is_refused():
    with pytest.raises(ContractViolation, match="p_filter jsonb got dict"):
        await RecordingDb("rada_api").call("fleet.vehicles_list", uuid4(), uuid4(), {"q": "KDA"})


async def test_a_naive_timestamp_is_refused():
    with pytest.raises(ContractViolation, match="timestamptz"):
        await RecordingDb("rada_worker").call_one("fleet.vehicle_for_imei", "352093081452991", datetime(2026, 10, 23))


async def test_a_procedure_of_another_role_is_refused():
    with pytest.raises(ContractViolation, match="not granted to rada_api"):
        await RecordingDb("rada_api").call_one("fleet.vehicle_for_imei", "352093081452991", None)


async def test_none_for_a_non_null_default_is_refused():
    with pytest.raises(ContractViolation, match="replaces a non-null default"):
        await RecordingDb("rada_worker").call_one("payments.job_process_inbox", 200, None)
    await RecordingDb("rada_worker").call_one("payments.job_process_inbox", 200)
    await RecordingDb("rada_worker").call_one("fleet.vehicle_for_imei", "352093081452991", None)


async def test_call_value_on_a_row_returning_procedure_is_refused():
    with pytest.raises(ContractViolation, match="returns rows"):
        await RecordingDb("rada_api").call_value("fleet.vehicle_get", uuid4(), uuid4(), uuid4())


async def test_unscripted_answers_follow_the_declared_shape():
    db = RecordingDb("rada_worker")
    row = await db.call_one("fleet.vehicle_for_imei", "352093081452991", datetime(2026, 10, 23, tzinfo=UTC))
    assert set(row) == {"vehicle_id", "tenant_id", "plate"}
    rows = await RecordingDb("rada_api").call("fleet.latest_positions", uuid4(), uuid4())
    assert list(rows[0])[-1] == "zone_name"


class SwappedTrips:
    def __init__(self, db):
        self.db = db

    async def trip_get(self, actor: UUID, tenant: UUID, trip: UUID):
        return await self.db.call_one("trips.trip_get", tenant, actor, trip)


async def test_two_same_typed_arguments_in_the_wrong_order_are_caught():
    with pytest.raises(ContractViolation, match=r"trips\.trip_get\.p_actor got .*, not actor"):
        await assert_arguments_line_up(SwappedTrips(RecordingDb("rada_api")), "trip_get", {})


async def test_a_json_key_the_procedure_never_reads_is_caught():
    db = RecordingDb("rada_api")
    with pytest.raises(ContractViolation, match=r"keys \['with_devices'\] are read by none"):
        await db.call("fleet.vehicles_list", uuid4(), uuid4(), json.dumps({"q": "kda", "with_devices": True}))
    await db.call("fleet.vehicles_list", uuid4(), uuid4(), json.dumps({"q": "kda", "with_device": True}))


async def test_a_parsed_payment_key_must_be_read_by_the_job_that_matches_it():
    db = RecordingDb("rada_api")
    parsed = {"amount_cents": 100, "trans_time": "2026-10-23T06:00:00+00:00", "short_code": "5123456"}
    with pytest.raises(ContractViolation, match=r"\['short_code'\]"):
        await db.call_value("payments.inbox_mark_parsed", 1, "TX1", json.dumps(parsed))
