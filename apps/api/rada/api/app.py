"""The API's composition root: the only place its adapters are built and its services wired to the routers. The
process runner opens the `rada_api` pool and serves what this returns; nothing here migrates or repairs the
database."""

from functools import partial

from fastapi import FastAPI

from rada.adapters import breach, sms, totp
from rada.adapters.clock import SystemClock
from rada.adapters.sms import PgCostMeter
from rada.adapters.sms.wording import SmsWordings
from rada.adapters.sms.wording_admin import SmsWordingAdmin
from rada.alerts.store import AlertsStore
from rada.api.routers import alerts, devices, fleet, live, payments, reports, sms_wordings, staff, team, trips, zones
from rada.api.security.app import install_security
from rada.api.services import Services
from rada.core.db import Db
from rada.core.settings import Settings
from rada.devices.admin import DeviceAdmin
from rada.fleet.store import FleetStore
from rada.identity.audit import AuditLog
from rada.identity.invites import Invites
from rada.identity.pg_store import PgIdentityStore, PgInviteStore
from rada.identity.ports import Clock, SmsSender
from rada.identity.service import Identity
from rada.identity.users import IdentityUsers
from rada.payments.store import PaymentsStore
from rada.reports.export import TripsExport
from rada.reports.store import ReportsStore
from rada.tenancy.store import TenancyStore
from rada.trips.store import TripsStore


def create_app(
    s: Settings,
    db: Db,
    *,
    clock: Clock | None = None,
    otp_sms: SmsSender | None = None,
    notice_sms: SmsSender | None = None,
) -> FastAPI:
    """`db` is the `rada_api` pool. Sign-in codes and invites send through separate metered gateways, OTP's and
    notices', so invites can never spend the reserve that keeps sign-in working. `clock`, `otp_sms` and `notice_sms`
    replace the configured ones in tests only."""
    clock = clock or SystemClock()
    meter = PgCostMeter(db, clock)
    otp_sms = otp_sms or sms.select(s, meter=meter, purpose="otp", clock=clock)
    notice_sms = notice_sms or sms.select(s, meter=meter, purpose="notice", clock=clock)
    store = PgIdentityStore(db)
    wordings = SmsWordings(db)
    identity = Identity(
        store,
        otp_sms,
        s,
        clock=clock,
        totp_verifier=totp.select(s),
        breach_checker=breach.select(s),
        wordings=wordings,
    )

    app = FastAPI(title="Rada", docs_url=None, redoc_url=None, openapi_url=None)

    install_security(app, settings=s, identity=identity, clock=clock)

    report_store = ReportsStore(db)
    app.state.services = Services(
        users=IdentityUsers(db),
        tenancy=TenancyStore(db),
        invites=Invites(PgInviteStore(db), store, notice_sms, clock, s, wordings),
        reports=report_store,
        export=TripsExport(report_store),
        fleet=FleetStore(db),
        alerts=AlertsStore(db),
        devices=partial(DeviceAdmin, db),
        trips=TripsStore(db),
        map_style_url=s.map_style_url,
        payments=PaymentsStore(db),
        sms_wordings=SmsWordingAdmin(db),
        clock=clock,
        audit=AuditLog(db),
    )

    app.include_router(staff.router)
    app.include_router(sms_wordings.router)
    app.include_router(team.router)
    app.include_router(reports.router)
    app.include_router(fleet.router)
    app.include_router(zones.router)
    app.include_router(devices.router)
    app.include_router(alerts.router)
    app.include_router(live.router)
    app.include_router(trips.router)
    app.include_router(payments.router)

    return app
