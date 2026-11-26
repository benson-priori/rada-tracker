"""`GET /staff/audit` over the real `audit.list_all` through `create_app`: the permission at the route and again in the
procedure, the filter refused at the edge, the cursor, and the `audit.viewed` row each page leaves. Every page asked
here filters on a fresh tenant, so the rows other tests write never reach it."""

from uuid import UUID, uuid4

import httpx
import pytest

from rada.adapters.email import FakeEmailGateway
from rada.api.app import create_app
from rada.identity.testing import FakeSms
from rada.identity.users import IdentityUsers
from rada.tenancy.store import TenancyStore
from tests.api.world import APP, BOOTSTRAP, World, fleet, invalid, member, refused, staff, staff_user
from tests.identity.conftest import settings_for_tests


@pytest.fixture
async def pg(api_db):
    otp, notice, email = FakeSms(), FakeSms(), FakeEmailGateway()
    settings = settings_for_tests().model_copy(update={"web_app_url": APP})
    app = create_app(settings, api_db, otp_sms=otp, notice_sms=notice, email_sender=email)
    transport = httpx.ASGITransport(app=app, client=(f"10.9.{uuid4().int % 250}.{uuid4().int % 250}", 40000))
    async with httpx.AsyncClient(transport=transport, base_url="http://rada.test") as client:
        yield World(app, client, otp, notice, email, IdentityUsers(api_db), TenancyStore(api_db))


async def page(pg: World, **params) -> dict:
    r = await pg.client.get("/staff/audit", params={k: str(v) for k, v in params.items()})
    assert r.status_code == 200, r.text
    return r.json()


async def as_super_on_a_fresh_tenant(pg: World) -> UUID:
    _, tenant = await fleet(pg)
    pg.act_as(staff(BOOTSTRAP, "super"))
    return tenant


async def test_each_page_leaves_one_viewed_row_and_never_holds_its_own(pg):
    tenant = await as_super_on_a_fresh_tenant(pg)
    first = await page(pg, tenant=tenant, what="audit.viewed")
    assert first == {"items": [], "before": None}
    [row] = (await page(pg, tenant=tenant, what="audit.viewed"))["items"]
    assert row["actor"] == str(BOOTSTRAP) and row["tenant"] == str(tenant) and row["what"] == "audit.viewed"
    assert row["meta"] == {
        "tenant": str(tenant),
        "who": None,
        "what": "audit.viewed",
        "before": None,
        "limit": 100,
        "rows": 0,
    }


async def test_the_cursor_walks_back_by_id_and_ends_on_a_short_page(pg):
    tenant = await as_super_on_a_fresh_tenant(pg)
    for _ in range(3):
        await page(pg, tenant=tenant, what="audit.viewed")
    one = await page(pg, tenant=tenant, what="audit.viewed", limit=2)
    ids = [r["id"] for r in one["items"]]
    assert len(ids) == 2 and ids[0] > ids[1] and one["before"] == ids[1]
    two = await page(pg, tenant=tenant, what="audit.viewed", limit=2, before=one["before"])
    [last] = two["items"]
    assert last["id"] < ids[1] and two["before"] is None
    [trace] = (await page(pg, tenant=tenant, what="audit.viewed", limit=1))["items"]
    assert trace["meta"]["before"] == ids[1] and trace["meta"]["rows"] == 1 and trace["meta"]["limit"] == 2


async def test_what_matches_an_action_exactly_or_a_dotted_prefix_never_a_pattern(pg):
    tenant = await as_super_on_a_fresh_tenant(pg)
    await page(pg, tenant=tenant, what="audit.viewed")
    prefix = await page(pg, tenant=tenant, what="audit.")
    assert prefix["items"] and all(r["what"].startswith("audit.") for r in prefix["items"])
    assert (await page(pg, tenant=tenant, what="audit"))["items"] == []
    assert (await page(pg, tenant=tenant, what="audit_viewed"))["items"] == []


async def test_tenant_and_actor_keep_only_their_rows(pg):
    tenant = await as_super_on_a_fresh_tenant(pg)
    _, other = await fleet(pg)
    await page(pg, tenant=other, what="audit.viewed")
    await page(pg, tenant=tenant, what="audit.viewed")
    mine = (await page(pg, tenant=tenant, actor=BOOTSTRAP))["items"]
    assert mine and all(r["tenant"] == str(tenant) and r["actor"] == str(BOOTSTRAP) for r in mine)
    assert (await page(pg, tenant=tenant, actor=uuid4()))["items"] == []


async def test_staff_without_audit_view_all_are_refused_at_the_route(pg):
    support = await staff_user(pg, "support")
    pg.act_as(staff(support, "support"))
    refused(await pg.client.get("/staff/audit"), 403, "permission_denied")


async def test_the_procedure_refuses_a_caller_the_route_let_through(pg):
    support = await staff_user(pg, "support")
    pg.act_as(staff(support, "super"))
    refused(await pg.client.get("/staff/audit"), 403, "permission_denied")


async def test_a_fleet_owner_is_refused(pg):
    owner, tenant = await fleet(pg)
    pg.act_as(member(owner, tenant, "owner"))
    refused(await pg.client.get("/staff/audit", params={"tenant": str(tenant)}), 403, "permission_denied")


@pytest.mark.parametrize(
    ("params", "path", "kind"),
    [
        ({"what": "payments.%"}, "query.what", "string_pattern_mismatch"),
        ({"what": "Payments"}, "query.what", "string_pattern_mismatch"),
        ({"what": "a" * 65}, "query.what", "string_pattern_mismatch"),
        ({"limit": "0"}, "query.limit", "greater_than_equal"),
        ({"limit": "501"}, "query.limit", "less_than_equal"),
        ({"before": "0"}, "query.before", "greater_than_equal"),
        ({"tenant": "not-a-uuid"}, "query.tenant", "uuid_parsing"),
        ({"actor": "not-a-uuid"}, "query.actor", "uuid_parsing"),
    ],
)
async def test_a_bad_filter_is_refused_before_the_database(pg, params, path, kind):
    pg.act_as(staff(BOOTSTRAP, "super"))
    invalid(await pg.client.get("/staff/audit", params=params), path, kind)
