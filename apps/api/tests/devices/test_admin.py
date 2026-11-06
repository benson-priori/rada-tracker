import json
from uuid import uuid4

from rada.devices.admin import DeviceAdmin
from tests.contract import RecordingDb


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
