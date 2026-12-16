"""One policy for every outbound SMS the identity module sends.

Every SMS path (OTP, step-up codes, invites) classifies provider failures the same way, so they cannot drift into
opposite policies. The four families come from the `SmsGateway` port's error taxonomy (ADR-0015):

- `BudgetExceeded`  the global SMS budget is spent. This is an abuse signal, not a provider fault, so it
  raises a `security.alert` through the store and is the one case that pages the developer (threat model A5,
  detection rule D8).
- `SmsPermanent`    per-recipient and final (`invalid_msisdn`, `blacklisted`, `do_not_disturb`). A retry can
  never help, so it is logged with its stable code for the number to be looked at.
- `SmsTemporary`    a transient provider fault. The caller may ask for another code.
- `SmsIndeterminate` the outcome is unknown: the message may already be on its way, so it is never resent.
"""

import logging
from typing import Literal, Protocol

from rada.adapters.email import EmailIndeterminate, EmailPermanent, EmailServiceRefused, EmailTemporary
from rada.adapters.sms import BudgetExceeded, SmsIndeterminate, SmsPermanent, SmsTemporary

log = logging.getLogger("rada.identity.delivery")

Outcome = Literal["sent", "budget_exhausted", "undeliverable", "provider_unavailable", "unknown", "failed"]


class AlertStore(Protocol):
    async def security_alert(self, rule: str, severity: str, subject: str, payload: dict) -> int: ...


async def deliver(
    store: AlertStore,
    send,
    *,
    purpose: str,
    subject: str,
) -> Outcome:
    """Run one send and classify the result. Never raises for a provider condition; the caller maps the
    outcome. `subject` identifies the principal for the alert and the log, never a phone number in clear."""
    try:
        result = await send()
    except BudgetExceeded as e:
        log.error("sms_budget_exhausted purpose=%s subject=%s code=%s", purpose, subject, e.code)
        await store.security_alert("sms_budget_exhausted", "critical", subject, {"purpose": purpose, "code": e.code})
        return "budget_exhausted"
    except SmsPermanent as e:
        log.warning("sms_undeliverable purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "undeliverable"
    except SmsTemporary as e:
        log.warning("sms_provider_unavailable purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "provider_unavailable"
    except SmsIndeterminate as e:
        log.warning("sms_outcome_unknown purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "unknown"
    except Exception:
        log.exception("sms_send_failed purpose=%s subject=%s", purpose, subject)
        return "failed"
    if not getattr(result, "accepted", True):
        log.warning("sms_not_accepted purpose=%s subject=%s", purpose, subject)
        return "undeliverable"
    return "sent"


async def deliver_email(
    store: AlertStore,
    send,
    *,
    purpose: str,
    subject: str,
) -> Outcome:
    """Run one email send and classify the result. Never logs raw addresses or codes."""
    _ = store
    try:
        result = await send()
    except EmailPermanent as e:
        log.warning("email_undeliverable purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "undeliverable"
    except EmailServiceRefused as e:
        log.error("email_service_refused purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "provider_unavailable"
    except EmailTemporary as e:
        log.warning("email_provider_unavailable purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "provider_unavailable"
    except EmailIndeterminate as e:
        log.warning("email_outcome_unknown purpose=%s subject=%s code=%s", purpose, subject, e.code)
        return "unknown"
    except Exception:
        log.exception("email_send_failed purpose=%s subject=%s", purpose, subject)
        return "failed"
    if not getattr(result, "accepted", True):
        log.warning("email_not_accepted purpose=%s subject=%s", purpose, subject)
        return "undeliverable"
    return "sent"
