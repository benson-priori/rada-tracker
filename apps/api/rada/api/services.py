from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Request

from rada.alerts.store import AlertsStore
from rada.devices.admin import DeviceAdmin
from rada.fleet.store import FleetStore
from rada.identity.invites import Invites
from rada.identity.users import IdentityUsers
from rada.reports.export import TripsExport
from rada.reports.store import ReportsStore
from rada.tenancy.store import TenancyStore


@dataclass(frozen=True, slots=True)
class Services:
    """What the app's routers call, built once by `create_app`."""

    users: IdentityUsers
    tenancy: TenancyStore
    invites: Invites
    reports: ReportsStore
    export: TripsExport
    fleet: FleetStore
    alerts: AlertsStore
    devices: Callable[[UUID], DeviceAdmin]
    """A `DeviceAdmin` bound to the signed-in staff user, one per request."""


def services(request: Request) -> Services:
    svc = getattr(request.app.state, "services", None)
    if svc is None:
        raise RuntimeError("create_app built no services")
    return svc
