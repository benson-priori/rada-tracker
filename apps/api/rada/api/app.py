"""The API's composition root: the only place its adapters are built and its services wired to the routers. The
process runner opens the `rada_api` pool and serves what this returns; nothing here migrates or repairs the
database."""

from functools import partial

from fastapi import APIRouter, FastAPI

from rada.adapters import breach, email, objects, payments as payment_sources, sms, totp
from rada.adapters.clock import SystemClock
from rada.adapters.closing import Closer
from rada.adapters.email import EmailGateway
from rada.adapters.objects import ObjectStore
from rada.adapters.sms import PgCostMeter, SmsGateway
from rada.adapters.sms.wording import SmsWordings
from rada.adapters.sms.wording_admin import SmsWordingAdmin
from rada.alerts.store import AlertsStore
from rada.api.routers import (
    alerts,
    deletion,
    devices,
    engine_thresholds,
    fleet,
    install,
    live,
    noise,
    ownership,
    payment_webhooks,
    payments,
    reports,
    routes,
    sms_wordings,
    staff,
    staff_deletions,
    staff_install,
    staff_noise,
    staff_phones,
    staff_stages,
    staff_vehicles,
    stage_names,
    team,
    trips,
    trips_preview,
    vehicle_members,
    zones,
)
from rada.api.security.app import install_security
from rada.api.services import Services
from rada.api.sms_wait import drain as drain_sms
from rada.api.transfers import Transfers
from rada.core.db import Db
from rada.core.settings import Settings
from rada.devices.admin import DeviceAdmin
from rada.fleet.named_stages import NamedStagesStore
from rada.fleet.store import FleetStore
from rada.identity.audit import AuditLog
from rada.identity.invites import Invites
from rada.identity.pg_store import PgIdentityStore, PgInviteStore
from rada.identity.phone_approval import PhoneApprovedNotice
from rada.identity.ports import Clock, EmailSender, SmsSender
from rada.identity.service import Identity
from rada.identity.users import IdentityUsers
from rada.install.field import FieldChecks
from rada.install.photos import JobPhotos
from rada.install.store import InstallStore
from rada.install.visits import Visits
from rada.payments.inbox import PaymentsInbox
from rada.payments.intake import PaymentIntake
from rada.payments.store import PaymentsStore
from rada.reports.export import TripsExport
from rada.reports.store import ReportsStore
from rada.tenancy.store import TenancyStore
from rada.trips.noise import NoiseStore
from rada.trips.store import TripsStore


def create_app(
    s: Settings,
    db: Db,
    *,
    clock: Clock | None = None,
    otp_sms: SmsSender | None = None,
    notice_sms: SmsSender | None = None,
    email_sender: EmailSender | None = None,
    object_store: ObjectStore | None = None,
) -> FastAPI:
    """`db` is the `rada_api` pool. Auth OTPs send through `email_sender` (AWS SES or fake); invites and notices send
    through the metered notice SMS gateway. `clock`, `otp_sms`, `notice_sms`, `email_sender` and `object_store`
    replace the configured ones in tests only, and stay their caller's to close."""
    clock = clock or SystemClock()
    meter = PgCostMeter(db, clock)
    closers: list[Closer] = []

    def closed_at_stop(gateway: SmsGateway | EmailGateway) -> SmsGateway | EmailGateway:
        closers.append(gateway.aclose)
        return gateway

    otp_sms = otp_sms or closed_at_stop(sms.select(s, meter=meter, purpose="otp", clock=clock))
    notice_sms = notice_sms or closed_at_stop(sms.select(s, meter=meter, purpose="notice", clock=clock))
    if email_sender is None:
        email_gw = email.select(s, clock=clock)
        closers.append(email_gw.aclose)
        email_sender = email_gw
    store = PgIdentityStore(db)
    wordings = SmsWordings(db)
    identity = Identity(
        store,
        otp_sms,
        s,
        email=email_sender,
        clock=clock,
        totp_verifier=totp.select(s),
        breach_checker=breach.select(s),
        wordings=wordings,
    )

    app = FastAPI(title="Rada", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.closers = closers
    app.state.drains = [drain_sms]

    install_security(app, settings=s, identity=identity, clock=clock, wider_bodies=(install.PHOTO_BODY,))

    report_store = ReportsStore(db)
    install_store = InstallStore(db)
    photos = JobPhotos(install_store, object_store or objects.select(s))
    tenancy_store = TenancyStore(db)
    app.state.services = Services(
        users=IdentityUsers(db),
        tenancy=tenancy_store,
        invites=Invites(PgInviteStore(db), store, notice_sms, clock, s, wordings),
        transfers=Transfers(tenancy_store, store, notice_sms, clock, s, wordings),
        phone_approved=PhoneApprovedNotice(store, notice_sms, wordings),
        reports=report_store,
        export=TripsExport(report_store),
        fleet=FleetStore(db),
        stages=NamedStagesStore(db),
        alerts=AlertsStore(db),
        devices=partial(DeviceAdmin, db),
        trips=TripsStore(db),
        noise=NoiseStore(db),
        map_style_url=s.map_style_url,
        payments=PaymentsStore(db),
        sms_wordings=SmsWordingAdmin(db),
        clock=clock,
        audit=AuditLog(db),
        install=install_store,
        field_checks=FieldChecks(install_store),
        photos=photos,
        visits=Visits(install_store, photos),
    )

    app.include_router(staff.router)
    app.include_router(sms_wordings.router)
    app.include_router(engine_thresholds.router)
    app.include_router(staff_noise.router)
    app.include_router(team.router)
    app.include_router(ownership.router)
    app.include_router(reports.router)
    app.include_router(fleet.router)
    app.include_router(vehicle_members.router)
    app.include_router(zones.router)
    app.include_router(stage_names.router)
    app.include_router(noise.router)
    app.include_router(devices.router)
    app.include_router(alerts.router)
    app.include_router(alerts.me_router)
    app.include_router(alerts.staff_router)
    app.include_router(live.router)
    app.include_router(trips_preview.router)
    app.include_router(trips.router)
    app.include_router(routes.router)
    app.include_router(payments.router)
    app.include_router(install.router)
    app.include_router(staff_install.router)
    app.include_router(staff_phones.router)
    app.include_router(staff_deletions.router)
    app.include_router(staff_vehicles.router)
    app.include_router(staff_stages.router)
    app.include_router(deletion.router)
    if "daraja" in s.payment_sources:
        app.include_router(_daraja_webhooks(s, db, clock, closers))

    return app


def _daraja_webhooks(s: Settings, db: Db, clock: Clock, closers: list[Closer]) -> APIRouter:
    """Safaricom's callbacks. The source is built unwrapped: the routes never call out, and its client closes
    at stop."""
    source = payment_sources.registry.build("daraja", s)
    closers.append(source.aclose)
    inbox = PaymentsInbox(db)
    intake = PaymentIntake(inbox, {"daraja_c2b": source, "daraja_billing": source})
    return payment_webhooks.router(source, inbox, intake, payment_webhooks.WebhookSecrets.from_settings(s), clock)
