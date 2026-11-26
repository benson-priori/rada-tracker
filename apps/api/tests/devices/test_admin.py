import json
from uuid import uuid4

from rada.devices.admin import Change, Correction, Device, DeviceAdmin, swap
from tests.contract import RecordingDb, assert_matches_returns


async def test_list_filters_reach_the_procedure_as_json_with_a_uuid_as_text_and_unset_keys_left_out():
    db, actor, tenant = RecordingDb("rada_api"), uuid4(), uuid4()
    await DeviceAdmin(db, actor).list_devices(status="assigned", tenant_id=tenant, online=None, limit=50)
    called_actor, filters = db.args_of("devices.list_devices")
    assert called_actor == actor
    assert json.loads(filters) == {"status": "assigned", "tenant_id": str(tenant), "limit": 50}


async def test_the_count_takes_the_same_filter():
    db, actor = RecordingDb("rada_api"), uuid4()
    await DeviceAdmin(db, actor).devices_count(q="kda", status=None)
    assert json.loads(db.args_of("devices.devices_count")[1]) == {"q": "kda"}


async def test_a_correction_sends_only_the_fields_it_changes_each_beside_the_value_read():
    db, actor = RecordingDb("rada_api"), uuid4()
    fix = Correction("354002395012527", plate=Change("KDM 295M", None))
    rows = await DeviceAdmin(db, actor).correct_records([fix], "plate taken off")
    called_actor, payload, reason = db.args_of("devices.correct_records")
    assert (called_actor, reason) == (actor, "plate taken off")
    assert json.loads(payload) == [{"imei": "354002395012527", "expected_plate": "KDM 295M", "plate": None}]
    assert [type(r) for r in rows] == [Device]


def test_a_swap_gives_each_tracker_the_other_s_value_guarded_by_its_own():
    assert swap("A", "B", sims=["S1", "S2"]) == (
        Correction("A", sim_iccid=Change("S1", "S2")),
        Correction("B", sim_iccid=Change("S2", "S1")),
    )
    assert [c.payload() for c in swap("A", "B", sims=["S1", None], plates=["P1", "P2"])] == [
        {"imei": "A", "expected_sim_iccid": "S1", "sim_iccid": None, "expected_plate": "P1", "plate": "P2"},
        {"imei": "B", "expected_sim_iccid": None, "sim_iccid": "S1", "expected_plate": "P2", "plate": "P1"},
    ]


def test_corrected_trackers_are_the_published_device_rows():
    assert_matches_returns(Device, "devices.correct_records")
