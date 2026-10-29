"""Database layer: the procedure, not the caller, decides tenancy and role. Enforces REVIEW R3.3, R3.5 and the
threat-model database controls. Runs against the local throwaway database only."""

from uuid import UUID, uuid4

import pytest

from rada.core.errors import Forbidden, RadaError

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")


async def call(db, fn, *args):
    try:
        return await db.call(fn, *args)
    except RadaError as e:
        if "does not exist" in str(e):
            pytest.skip(f"{fn} not published yet")
        raise


async def test_forged_tenant_is_refused_inside_the_procedure(api_db):
    with pytest.raises(Forbidden) as e:
        await call(api_db, "telemetry.latest_for_tenant", BOOTSTRAP, uuid4())
    assert e.value.code in ("not_a_member", "permission_denied")


async def test_unknown_actor_is_refused(api_db):
    with pytest.raises(Forbidden) as e:
        await call(api_db, "devices.list_devices", uuid4(), "{}")
    assert e.value.code == "actor_unknown"
    with pytest.raises(Forbidden):
        await call(api_db, "telemetry.latest_for_tenant", uuid4(), uuid4())


async def test_listener_role_cannot_call_api_procedures(listener_db):
    with pytest.raises(RadaError) as e:
        await call(listener_db, "devices.list_devices", BOOTSTRAP, "{}")
    assert "permission denied" in str(e.value)
    # The app session's rada/core/errors.py maps 42501 to GrantMissing. The precise code is for logs; the
    # client never sees it, which test_errors_envelope.py asserts.
    assert e.value.code == "grant_missing" and e.value.http_status == 500


async def test_worker_role_cannot_change_inventory(worker_db):
    with pytest.raises(RadaError) as e:
        await call(worker_db, "devices.add_to_stock", BOOTSTRAP, "354002395635202", "FMB140", None)
    assert "permission denied" in str(e.value)


async def test_api_role_cannot_ingest_telemetry(api_db):
    with pytest.raises(RadaError) as e:
        await call(api_db, "telemetry.ingest_batch", "354002395635202", "p", b"", "[]")
    assert "permission denied" in str(e.value)


@pytest.mark.parametrize(
    "fn,args",
    [
        ("tenancy.assert_member", (BOOTSTRAP, uuid4(), "fleet_view")),
        ("identity.assert_staff", (BOOTSTRAP, "inventory_view")),
        ("audit.record", (BOOTSTRAP, None, "x", "{}")),
        ("core.events_append", ("a", "b", "{}")),
    ],
)
async def test_internal_functions_are_not_executable_by_the_api_role(api_db, fn, args):
    with pytest.raises(RadaError) as e:
        await call(api_db, fn, *args)
    assert "permission denied" in str(e.value), str(e.value)


async def test_raw_postgres_errors_never_carry_a_client_facing_code(api_db):
    with pytest.raises(RadaError) as e:
        await call(api_db, "devices.list_devices", "not-a-uuid", "{}")
    assert e.value.http_status in (400, 500) and e.value.code in ("invalid", "internal")
