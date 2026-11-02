"""The security notice: a `high` or `critical` security alert is texted to the staff it names, or to the supers when it
names no one or no one it names has a phone, so a guarded SMS wording changed in the staff panel, or an attack the
API detects, reaches a person.

It is sent straight through the metered security gateway, which may use the notice share's reserve, one SMS per
recipient. The SMS says only the severity and the rule; the subject and any detail (a wording's old and new text)
stay in the audit row, and no phone is logged."""

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, get_args
from uuid import UUID

from rada.adapters.clock.port import Clock
from rada.adapters.sms import SmsGateway
from rada.adapters.sms.port import SmsIndeterminate, SmsPermanent
from rada.adapters.sms.wording import Wordings
from rada.core.outbox import Event, Handler
from rada.identity.jobs import AlertRecipient, IdentityJobs

log = logging.getLogger("rada.worker.security_notice")

CONSUMER = "worker.security_notice"
SECURITY_ALERT = "security.alert"
WORDING = "security.alert"
TOLD = {"high": 1, "critical": 2}
"""The severities a person is told of, ranked; `low` and `medium` stay in the audit log."""
Outcome = Literal["sent", "unreached", "quiet"]
OUTCOMES: tuple[Outcome, ...] = get_args(Outcome)
"""What a told-of alert came to, one each: it reached someone, it reached no one, or its rule was quiet."""


@dataclass(frozen=True, slots=True)
class Quiet:
    until: datetime
    rank: int


class SecurityNotice:
    """Handles `security.alert`. At-least-once: a temporary SMS failure raises, so the stream holds and the retry may
    text earlier recipients again. A permanent or indeterminate failure for one recipient is logged and the rest are
    told; an indeterminate one is never resent. Once an alert reaches someone (a send accepted or indeterminate), its
    rule is quiet for `quiet` (zero: never) unless it is in `always` or a higher severity arrives; an alert that reached
    no one leaves the window as it was. The quiet state is this process's; a restart clears it. Each told-of alert
    `tally`s its outcome once it is handled, so a retried one counts once."""

    def __init__(
        self,
        identity: IdentityJobs,
        sms: SmsGateway,
        wordings: Wordings,
        clock: Clock,
        *,
        quiet: timedelta,
        always: Collection[str],
        tally: Callable[[Outcome], None],
    ):
        self.identity = identity
        self.sms = sms
        self.wordings = wordings
        self.clock = clock
        self.quiet = quiet
        self.always = frozenset(always)
        self.tally = tally
        self.quiet_until: dict[str, Quiet] = {}

    @property
    def handlers(self) -> dict[str, Handler]:
        return {SECURITY_ALERT: self.alert}

    async def alert(self, event: Event) -> None:
        rule, severity = str(event.payload.get("rule")), str(event.payload.get("severity"))
        rank = TOLD.get(severity)
        if rank is None:
            return
        about = {"event_id": event.id, "rule": rule, "severity": severity}
        now = self.clock.now()
        if self.quieted(rule, rank, now):
            log.info("alert inside its rule's quiet window", extra={"event": "security_notice.quiet", **about})
            self.tally("quiet")
            return
        recipients = await self.recipients(named(event.payload.get("notify")), about)
        body = (await self.wordings.template(WORDING)).render({"severity": severity, "rule": rule.replace("_", " ")})
        told = unknown = 0
        for r in recipients:
            who = {**about, "user": str(r.user_id)}
            if r.phone is None:
                log.warning("no phone on file to tell", extra={"event": "security_notice.no_phone", **who})
                continue
            try:
                await self.sms.send(r.phone, body, f"security_alert:{event.id}:{r.user_id}")
            except SmsPermanent as e:
                log.error("refused", extra={"event": "security_notice.refused", "code": e.code, **who})
                continue
            except SmsIndeterminate:
                log.error("outcome unknown; not resent", extra={"event": "security_notice.indeterminate", **who})
                unknown += 1
                continue
            told += 1
        if told or unknown:
            self.quiet_from(rule, rank, now)
            log.info("staff told", extra={"event": "security_notice.sent", "told": told, "unknown": unknown, **about})
            self.tally("sent")
            return
        log.error(
            "the alert reached no one",
            extra={"event": "security_notice.unreached", "recipients": len(recipients), **about},
        )
        self.tally("unreached")

    async def recipients(self, users: list[UUID] | None, about: dict) -> list[AlertRecipient]:
        """The named staff, or every super when none of them has a phone to text."""
        found = await self.identity.security_alert_recipients(users)
        if users is None or any(r.phone for r in found):
            return found
        log.warning(
            "named staff unreachable; telling the supers", extra={"event": "security_notice.to_supers", **about}
        )
        return await self.identity.security_alert_recipients(None)

    def quieted(self, rule: str, rank: int, now: datetime) -> bool:
        if rule in self.always:
            return False
        window = self.quiet_until.get(rule)
        return window is not None and now < window.until and rank <= window.rank

    def quiet_from(self, rule: str, rank: int, now: datetime) -> None:
        if self.quiet <= timedelta(0) or rule in self.always:
            return
        window = self.quiet_until.get(rule)
        held = window.rank if window is not None and now < window.until else 0
        self.quiet_until[rule] = Quiet(now + self.quiet, max(rank, held))


def named(notify: object) -> list[UUID] | None:
    """The staff an alert names; None (every super) when it names no one, so an alert about the only super's own
    change still reaches a super."""
    if not isinstance(notify, list) or not notify:
        return None
    return [UUID(str(u)) for u in notify]
