"""The office approves or declines a technician's replacement phone. A technician who already holds an active phone and
registers another gets it as `pending` (`POST /devices/register`) and cannot sign in on it until staff approve it here.
Approving hands that phone the technician's account and locks the old one, so it needs `technicians_edit`, a fresh
step-up and its own fail-closed rate class; declining locks the waiting phone for good, under the same gates and a
class of its own. The technician is texted once an approval has committed, and the answer says how that SMS went.
Auto-approval lets one technician's new phones become active on registration until a date, for a store review
account; switching it on or off needs the same permission and step-up, under a fail-closed class of its own. These
are the technicians' phones, not the trackers of `/staff/devices`."""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from rada.api.models_phones import (
    PENDING_SHOWN,
    PendingCountOut,
    PendingPhoneOut,
    PendingPhonesOut,
    PhoneApprovedOut,
    PhoneAutoApproval,
    PhoneAutoApprovalItem,
    PhoneAutoApprovals,
    PhoneAutoApproveIn,
    PhoneDecisionIn,
    PhoneDeclinedOut,
    PhoneOut,
)
from rada.api.security.deps import current_actor, rate_limited, requires, requires_step_up, runtime
from rada.api.services import services
from rada.api.sms_wait import SmsWait
from rada.identity.actor import Actor

log = logging.getLogger("rada.api.staff_phones")
router = APIRouter(prefix="/staff/technician-phones", tags=["staff"], dependencies=[Depends(rate_limited("api"))])
EDIT = [Depends(requires("technicians_edit")), Depends(requires_step_up)]
APPROVE = [Depends(rate_limited("phone_approve")), *EDIT]
DECLINE = [Depends(rate_limited("phone_decline")), *EDIT]
AUTO_APPROVE = [Depends(rate_limited("phone_auto_approve")), *EDIT]
VIEW = [Depends(requires("technicians_view"))]
APPROVED_SMS = SmsWait(log, "phone_approved_sms_failed")


@router.get("/pending", response_model=PendingPhonesOut, dependencies=VIEW)
async def pending_phones(
    request: Request, user_id: UUID | None = None, actor: Actor = Depends(current_actor)
) -> PendingPhonesOut:
    """Oldest first, at most `PENDING_SHOWN`, with each technician's name, number and status (one read, no
    per-person lookups); `user_id` narrows to one technician. `total` counts every waiting phone, shown or not. A
    disabled technician's phone is listed so it can be declined; approving it answers `409 technician_disabled`."""
    found = await runtime(request).identity.devices.pending(actor, user_id, PENDING_SHOWN)
    return PendingPhonesOut(items=[PendingPhoneOut.of(p) for p in found.items], total=found.total)


@router.get("/pending/count", response_model=PendingCountOut, dependencies=VIEW)
async def pending_count(request: Request, actor: Actor = Depends(current_actor)) -> PendingCountOut:
    """How many phones are waiting, for the office's menu count and alert. It names no technician and no number, so
    the office can ask for it on every page."""
    found = await runtime(request).identity.devices.pending(actor, None, 1)
    return PendingCountOut(total=found.total)


@router.post("/{device_id}/approve", response_model=PhoneApprovedOut, dependencies=APPROVE)
async def approve_phone(
    device_id: UUID, body: PhoneDecisionIn, request: Request, actor: Actor = Depends(current_actor)
) -> PhoneApprovedOut:
    """The phone becomes the technician's only active one; every other active phone of theirs is locked and signed
    out, any other phone of theirs still waiting is locked too, and the database writes `identity.device_approved`.
    The approval commits before the technician is texted to request a sign-in code on it, so the SMS never undoes
    it, and `sms` says how the SMS went. Approving the active phone again answers `changed: false` and
    `sms: not_sent`. A locked phone answers `409 phone_not_pending`, and a disabled technician's phone
    `409 technician_disabled`."""
    approval = await runtime(request).identity.devices.approve(actor, body.user_id, device_id)
    phone = PhoneOut.of(approval.phone)
    if not approval.changed:
        return PhoneApprovedOut(phone=phone, changed=False, sms="not_sent")
    sms = await APPROVED_SMS.status(services(request).phone_approved.send(body.user_id, device_id), device=device_id)
    log.info("phone_approved actor=%s user=%s device=%s sms=%s", actor.user_id, body.user_id, device_id, sms)
    return PhoneApprovedOut(phone=phone, changed=True, sms=sms)


@router.post("/{device_id}/decline", response_model=PhoneDeclinedOut, dependencies=DECLINE)
async def decline_phone(
    device_id: UUID, body: PhoneDecisionIn, request: Request, actor: Actor = Depends(current_actor)
) -> PhoneDeclinedOut:
    """The waiting phone is locked, so it can never sign in; the technician's active phone and sessions are kept, and
    the database writes `identity.device_declined`. Nobody is texted. Declining it again answers `changed: false`.
    The active phone answers `409 phone_not_pending`: approving another phone is what retires it. Only a fresh
    registration brings a declined phone back."""
    decision = await runtime(request).identity.devices.decline(actor, body.user_id, device_id)
    if decision.changed:
        log.info("phone_declined actor=%s user=%s device=%s", actor.user_id, body.user_id, device_id)
    return PhoneDeclinedOut(phone=PhoneOut.of(decision.phone), changed=decision.changed)


@router.get("/auto-approvals", response_model=PhoneAutoApprovals, dependencies=VIEW)
async def auto_approvals(request: Request, actor: Actor = Depends(current_actor)) -> PhoneAutoApprovals:
    """The technicians whose new phones are approved automatically now, soonest to end first, at most
    `AUTO_APPROVALS_SHOWN`. A switch past its date is left out; it no longer has any effect."""
    found = await runtime(request).identity.devices.auto_approvals(actor)
    return PhoneAutoApprovals(items=[PhoneAutoApprovalItem.of(t) for t in found])


@router.put("/{user_id}/auto-approve", response_model=PhoneAutoApproval, dependencies=AUTO_APPROVE)
async def auto_approve(
    user_id: UUID, body: PhoneAutoApproveIn, request: Request, actor: Actor = Depends(current_actor)
) -> PhoneAutoApproval:
    """Until `until`, a phone the technician registers becomes active at once and their other phones are locked, as
    if the office approved it; the database writes `identity.device_auto_approved` each time. A repeat replaces the
    date. `400 until_invalid` for a date not in the future, `404 technician_unknown` for anyone but a technician,
    `409 user_disabled` for a disabled one."""
    switch = await runtime(request).identity.devices.auto_approve(actor, user_id, body.until)
    log.info("phone_auto_approve_set actor=%s user=%s until=%s", actor.user_id, user_id, switch.until.isoformat())
    return PhoneAutoApproval.of(switch)


@router.delete("/{user_id}/auto-approve", status_code=204, dependencies=AUTO_APPROVE)
async def stop_auto_approve(user_id: UUID, request: Request, actor: Actor = Depends(current_actor)) -> Response:
    """New phones wait for the office again. Safe to repeat: with no switch on, nothing is written."""
    if await runtime(request).identity.devices.stop_auto_approve(actor, user_id):
        log.info("phone_auto_approve_cleared actor=%s user=%s", actor.user_id, user_id)
    return Response(status_code=204)
