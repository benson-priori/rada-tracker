from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Request

from rada.adapters.sms.wording_admin import SmsWordingAdmin
from rada.alerts.store import AlertsStore
from rada.api.transfers import Transfers
from rada.devices.admin import DeviceAdmin
from rada.fleet.named_stages import NamedStagesStore
from rada.fleet.store import FleetStore
from rada.identity.audit import AuditLog
from rada.identity.invites import Invites
from rada.identity.phone_approval import PhoneApprovedNotice
from rada.identity.ports import Clock
from rada.identity.users import IdentityUsers
from rada.install.field import FieldChecks
from rada.install.photos import JobPhotos
from rada.install.store import InstallStore
from rada.install.visits import Visits
from rada.payments.store import PaymentsStore
from rada.reports.export import TripsExport
from rada.reports.store import ReportsStore
from rada.tenancy.store import TenancyStore
from rada.trips.noise import NoiseStore
from rada.trips.store import TripsStore


@dataclass(frozen=True, slots=True)
class Services:
    """What the app's routers call, built once by `create_app`."""

    users: IdentityUsers
    tenancy: TenancyStore
    invites: Invites
    transfers: Transfers
    phone_approved: PhoneApprovedNotice
    """The SMS to a technician whose new phone the office approved, sent after the approval commits."""
    reports: ReportsStore
    export: TripsExport
    fleet: FleetStore
    stages: NamedStagesStore
    """Named stages: a fleet's suggestions of the names passengers use, and the stages staff keep."""
    alerts: AlertsStore
    devices: Callable[[UUID], DeviceAdmin]
    """A `DeviceAdmin` bound to the signed-in staff user, one per request."""
    trips: TripsStore
    noise: NoiseStore
    """Noise runs: which kinds a fleet shows, and the runs of a vehicle's day. Display only, never a trip read."""
    map_style_url: str
    """`Settings.map_style_url`, the style the live map draws on."""
    payments: PaymentsStore
    sms_wordings: SmsWordingAdmin
    clock: Clock
    """The app's clock, the one security reads; "today" comes from here, never from the wall."""
    audit: AuditLog
    install: InstallStore
    field_checks: FieldChecks
    """The window checks a technician runs, judged on the database's clock over `install`."""
    photos: JobPhotos
    """A technician's installation photos: the image to the object store, its record to `install`."""
    visits: Visits
    """The end of a visit over `install`, after which the photo files no record names are removed."""


def services(request: Request) -> Services:
    svc = getattr(request.app.state, "services", None)
    if svc is None:
        raise RuntimeError("create_app built no services")
    return svc
