# Suspected SIM-swap account takeover

Plan 9.3 vector 2: an attacker who takes over an owner's phone number receives the OTP, signs in, and changes
the vehicle's payment till or transfers ownership. The money then flows to them with no technical fault on our
side. The controls are the security track's (step-up, the 24-hour cooling period after a phone or device
change, notification to the old number, audited ownership transfer); this page is what Ops does when it is
reported or detected.

Treat a report from an owner as credible immediately. Containment first, investigation second.

## Symptoms

- An owner says they lost mobile service, or received an unexpected SIM-change message from their carrier.
- A payment target (till or paybill account) changed without the owner's knowledge.
- Detection: a sign-in from a new device or country followed by a sensitive change attempt, several OTP sends
  to one number, or an ownership transfer started within 24 hours of a phone-number change.

## Contain (minutes, in this order)

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
R=/opt/rada/current/.venv/bin/radactl
```

1. **Revoke every session of the affected user.** Until `radactl identity` ships, through the procedure:
   `identity.sessions_revoke_all(<staff actor>, <user id>)`. This is instant because sessions are opaque and
   server side (ADR-0016).
2. **Freeze the money path.** Confirm whether the payment target changed; if it did, the previous value is in
   the audit log and must be restored by the owner through the normal, step-up protected path, not by us.
   While in doubt, no payment target change is accepted for that tenant.
3. **Do not send anything to the phone number**, it may be the attacker's. Reach the owner on a second
   channel the business already knows.
4. **Preserve the evidence before anything else is changed:** the audit rows, the login events and the
   sessions list for that user, and the `TransID` values of payments in the window.

## Investigate

```
psql "$RADA_DB_OWNER_DSN" -c "select * from audit.list_for_tenant('<staff actor>', '<tenant>', 200)"
journalctl -u rada-api -o cat | jq -c 'select(.actor_id=="<user id>")' | tail -100
```
Build a timeline: when the number changed, when the device registered, which sensitive actions were attempted
and which succeeded, and whether the cooling period blocked them. The audit log is append-only for seven
years, so the timeline is authoritative.

## Recover

1. The owner re-verifies on a number they control, with identity confirmation by a human, and the old
   number's sessions and devices stay revoked.
2. Any change the attacker made is reverted by the owner through the audited path, with Ops recording what was
   reverted and when.
3. Payments misdirected while the till was wrong are a commercial matter between the owner and Safaricom; our
   contribution is the exact timeline and the audit trail.

## Verification

- No active session for the user except the newly established one.
- Payment target matches what the owner states, and the audit log shows who set it.
- The cooling period is in force for the next 24 hours for till changes and ownership transfer.

## Follow-up

- If any control did not hold (the cooling period was not applied, the old number was not notified, a
  sensitive route accepted the change without step-up), that is a security defect: file it for the security
  track the same day with the exact timeline, and expect a regression test.
- If the attack was detected by a person rather than by a rule, the detection rule is missing: add it to
  `docs/security/detection.md` and the alert to `docs/ops/alerts.md`.
- Tell the user. An attempted takeover on a pilot tenant is information the business needs, not only an
  engineering event.
