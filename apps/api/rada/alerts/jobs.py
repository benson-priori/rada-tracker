from datetime import timedelta

from rada.alerts.models import (
    AlertRules,
    IdleRun,
    PaymentAlertRun,
    Pruned,
    PushReceiptDue,
    PushReceiptRecorded,
    Sweep,
    TrackerSilentRun,
)
from rada.core.db import Db
from rada.core.records import from_row, from_rows


class AlertsJobs:
    """The `rada_worker` alerts jobs. Each window is the worker's schedule setting, stated at the call."""

    def __init__(self, db: Db):
        self.db = db

    async def notifications_sweep(self) -> Sweep:
        """Requeues claims whose lease ran out before `begin_send`, marks those lost after it `unknown`, and expires
        the rest; at most 5000 rows of each per call, so call it again while it returns full counts."""
        return from_row(Sweep, await self.db.call_one("alerts.job_notifications_sweep"))

    async def trip_payment_alerts(self, *, grace: timedelta, lookback: timedelta, low_ratio: float) -> PaymentAlertRun:
        row = await self.db.call_one("alerts.job_trip_payment_alerts", grace, lookback, low_ratio)
        return from_row(PaymentAlertRun, row)

    async def tracker_silent(self, *, silent_for: timedelta, parked_for: timedelta, limit: int) -> TrackerSilentRun:
        """Raises `tracker_silent` once per silence of a linked tracker, oldest first and at most `limit` per call,
        so call it again while `considered` equals `limit`. A tracker whose last fix had the ignition on is silent
        after `silent_for`, a parked one (ignition off or unknown) after `parked_for`."""
        row = await self.db.call_one("alerts.job_tracker_silent", silent_for, limit, parked_for)
        return from_row(TrackerSilentRun, row)

    async def rules(self) -> AlertRules:
        """The thresholds staff set last, read on every run so a change takes effect without a restart."""
        return from_row(AlertRules, await self.db.call_one("alerts.rules_current"))

    async def tracker_silent_by_rules(self, *, limit: int) -> TrackerSilentRun:
        """`tracker_silent` with the windows staff set (`alerts.rules_current`)."""
        rules = await self.rules()
        return await self.tracker_silent(silent_for=rules.silent_for, parked_for=rules.parked_for, limit=limit)

    async def idle_at_terminus(self, *, limit: int) -> IdleRun:
        """Raises `idle_at_terminus` once per wait that outlasts the terminus's usual one, by the thresholds staff
        set, at most `limit` per call, so call it again while `considered` equals `limit`; and resolves the open ones
        whose vehicle has since started a trip or left the terminus."""
        return from_row(IdleRun, await self.db.call_one("alerts.job_idle_at_terminus", limit))

    async def prune(self, *, keep: timedelta, limit: int = 10_000) -> Pruned:
        """Deletes finished notifications, settled reservations and delivery reports nothing holds, at most `limit`
        of each per call, so call it again while any count equals `limit`."""
        return from_row(Pruned, await self.db.call_one("alerts.job_prune", keep, limit))

    async def release_stale_sms_reservations(self, *, older_than: timedelta) -> int:
        """Gives back SMS budget reserved by a sender that died before settling (adapters review F7)."""
        return int(await self.db.call_value("alerts.job_release_stale_sms_reservations", older_than))

    async def push_receipts_due(self, *, limit: int) -> list[PushReceiptDue]:
        """Push tickets sent 15 minutes to 24 hours ago whose receipt is not kept yet, oldest first."""
        return from_rows(PushReceiptDue, await self.db.call("alerts.push_receipts_due", limit))

    async def push_receipt_record(
        self, ticket: str, state: str, failure_reason: str | None = None
    ) -> PushReceiptRecorded:
        """Keeps one receipt; a repeat changes nothing, and `device_not_registered` disables the token."""
        row = await self.db.call_one("alerts.push_receipt_record", ticket, state, failure_reason)
        return from_row(PushReceiptRecorded, row)
