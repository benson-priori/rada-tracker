"""Every event type a consumer may subscribe to: the types the procedures append to `core.events`, plus those the
trip engine sends through `trips.engine_apply`. `tests/core/test_outbox.py` checks each against `db/`, so a handler
keyed on a misspelt or retired type fails when its `Outbox` is built instead of silently dropping events."""

EVENT_TYPES = frozenset(
    {
        "alerts.raised",
        "device.attestation_failed",
        "device.duplicate_session",
        "device.offline",
        "device.online",
        "fleet.device_linked",
        "fleet.device_unlinked",
        "fleet.payment_target_set",
        "fleet.vehicle_created",
        "fleet.vehicle_status_set",
        "fleet.zone_set_published",
        "identity.phone_changed",
        "install.job_activated",
        "install.job_created",
        "install.job_returned",
        "install.owner_notified",
        "install.request_created",
        "payments.reversed",
        "security.alert",
        "telemetry.received",
        "tenancy.member_joined",
        "tenancy.ownership_transferred",
        "tenancy.tenant_created",
        "tenancy.tenant_status_set",
        "tenancy.transfer_started",
        "trips.trip_closed",
    }
)
