"""Every app wrapper passes each argument to the procedure parameter of the same name. The offline harness checks
count, type and grant, which a swap of two same-typed arguments (actor and tenant, vehicle and trip) passes; this
calls each method with distinct values and checks where each one landed."""

import inspect
from collections import defaultdict
from datetime import UTC, datetime
from typing import get_type_hints
from uuid import uuid4

import pytest

from rada.adapters.payments import PaymentMessage
from rada.alerts.jobs import AlertsJobs
from rada.alerts.models import AlertFilter, Claimed
from rada.alerts.notices import Notices
from rada.alerts.store import AlertsStore
from rada.billing.admin import BillingAdmin
from rada.billing.approvals import Approvals
from rada.billing.jobs import BillingJobs
from rada.billing.money_in import MoneyIn
from rada.billing.store import BillingStore
from rada.core.collection_shortcodes import CollectionShortcodes
from rada.core.maintenance import CoreJobs
from rada.devices.admin import DeviceAdmin
from rada.devices.jobs import DeviceJobs
from rada.devices.pg_store import PgDeviceStore
from rada.fleet.lookups import FleetLookups
from rada.fleet.models import LearnedPlaceFilter, StaffVehicleFilter, Till, VehicleFilter
from rada.fleet.named_stages import NamedStagesStore, StageFilter, SuggestionFilter
from rada.fleet.store import FleetStore
from rada.identity.jobs import IdentityJobs
from rada.identity.pg_store import PgInviteStore
from rada.identity.users import IdentityUsers, UserFilter
from rada.install import checks
from rada.install.checks import CheckOutcome, TrackerState
from rada.install.models import JobFilter, Photo, RequestFilter
from rada.install.store import InstallStore
from rada.payments.inbox import PaymentsInbox
from rada.payments.jobs import PaymentsJobs
from rada.payments.store import PaymentsStore
from rada.tenancy.models import TenantFilter
from rada.tenancy.store import TenancyStore
from rada.trips.engine import Batch, run
from rada.trips.engine_store import EngineStore
from rada.trips.store import TripsStore
from tests.contract import RecordingDb, assert_arguments_line_up
from tests.trips.tracks import Track, zones

AT = datetime(2026, 10, 24, 6, tzinfo=UTC)
EXAMPLES = {
    AlertFilter: AlertFilter(status="open"),
    Claimed: Claimed(7, uuid4(), uuid4(), "sms", "alert.no_payment", {}, 0, None, "ntf:7", "+254712345678", 9),
    VehicleFilter: VehicleFilter(q="kda"),
    StaffVehicleFilter: StaffVehicleFilter(status="active", q="kda", limit=50, offset=0),
    LearnedPlaceFilter: LearnedPlaceFilter(status="candidate", kind="turn", min_visits=2, limit=50),
    StageFilter: StageFilter(status="active", q="konja", near=(-1.28, 36.82), within_m=400, limit=50, offset=0),
    SuggestionFilter: SuggestionFilter(status="open", limit=50, offset=0),
    Till: Till("5123456"),
    RequestFilter: RequestFilter(status="new"),
    TenantFilter: TenantFilter(status="active"),
    UserFilter: UserFilter(status="active"),
    JobFilter: JobFilter(since=AT),
    Photo: Photo("before", "jobs/j1/before.jpg", "a" * 64, 123456, "image/jpeg"),
    CheckOutcome: checks.sim(TrackerState(True, AT, "8925402", "8925402", False, AT), AT, AT),
    Batch: run(None, Track().dwell(300).drive(east_m=10000).dwell(300).positions, zones()),
    PaymentMessage: PaymentMessage(
        trans_id="TX12345678",
        amount_cents=5000,
        trans_time_utc=AT,
        shortcode="5123456",
        account_ref="",
        msisdn_masked="2547****5678",
        payer_name="TEST PAYER",
        raw={},
        kind="till",
    ),
}
WRAPPERS = [
    (CoreJobs, "rada_worker"),
    (DeviceJobs, "rada_worker"),
    (AlertsStore, "rada_api"),
    (Notices, "rada_worker"),
    (AlertsJobs, "rada_worker"),
    (FleetStore, "rada_api"),
    (NamedStagesStore, "rada_api"),
    (FleetLookups, "rada_worker"),
    (InstallStore, "rada_api"),
    (PaymentsStore, "rada_api"),
    (PaymentsInbox, "rada_api"),
    (PaymentsJobs, "rada_worker"),
    (TripsStore, "rada_api"),
    (EngineStore, "rada_worker"),
    (DeviceAdmin, "rada_api"),
    (PgDeviceStore, "rada_listener"),
    (BillingStore, "rada_api"),
    (BillingAdmin, "rada_api"),
    (Approvals, "rada_api"),
    (MoneyIn, "rada_api"),
    (BillingJobs, "rada_worker"),
    (CollectionShortcodes, "rada_api"),
    (TenancyStore, "rada_api"),
    (IdentityUsers, "rada_api"),
    (PgInviteStore, "rada_api"),
    (IdentityJobs, "rada_worker"),
]
BOUND = {DeviceAdmin: (uuid4(),)}
SCRIPTS = {PgInviteStore: {"tenancy.invite_accept": {"tenant_id": uuid4(), "role": "viewer", "vehicle_scope": None}}}
METHODS = [
    (cls, role, name)
    for cls, role in WRAPPERS
    for name, member in inspect.getmembers(cls, inspect.iscoroutinefunction)
    if not name.startswith("_")
]


@pytest.mark.parametrize(("cls", "role", "method"), METHODS, ids=[f"{c.__name__}.{m}" for c, _, m in METHODS])
async def test_each_argument_reaches_the_parameter_of_its_name(cls, role, method):
    wrapper = cls(RecordingDb(role, SCRIPTS.get(cls)), *BOUND.get(cls, ()))
    checked = await assert_arguments_line_up(wrapper, method, EXAMPLES)
    assert swappable(getattr(cls, method)) <= checked, f"{cls.__name__}.{method}: a same-typed argument is unchecked"


def swappable(fn) -> set[str]:
    """The arguments that share a type with another argument of the same method: the ones a swap can hit."""
    by_type: dict[str, set[str]] = defaultdict(set)
    for name, hint in get_type_hints(fn).items():
        if name not in {"return", "self"} and hint is not bool:
            by_type[str(hint)].add(name)
    return {n for names in by_type.values() if len(names) > 1 for n in names}
