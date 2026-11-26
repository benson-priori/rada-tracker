from uuid import uuid4

import httpx
import pytest

from rada.adapters.email import FakeEmailGateway
from rada.adapters.objects import MemoryObjectStore
from rada.api.app import create_app
from rada.core.errors import RadaError
from rada.identity.testing import FakeSms
from rada.identity.users import IdentityUsers
from rada.tenancy.store import TenancyStore
from tests.api.world import APP, BOOTSTRAP, World
from tests.identity.conftest import settings_for_tests


@pytest.fixture
async def world(api_db):
    try:
        await api_db.call_one("identity.user_get", BOOTSTRAP, BOOTSTRAP)
    except RadaError as e:
        if "does not exist" in str(e) or "permission denied" in str(e):
            pytest.skip("identity user procedures not published yet")
        raise
    otp, notice, email = FakeSms(), FakeSms(), FakeEmailGateway()
    settings = settings_for_tests().model_copy(update={"web_app_url": APP})
    app = create_app(
        settings, api_db, otp_sms=otp, notice_sms=notice, email_sender=email, object_store=MemoryObjectStore()
    )
    transport = httpx.ASGITransport(app=app, client=(f"10.9.{uuid4().int % 250}.{uuid4().int % 250}", 40000))
    async with httpx.AsyncClient(transport=transport, base_url="http://rada.test") as client:
        yield World(app, client, otp, notice, email, IdentityUsers(api_db), TenancyStore(api_db))
