# A security alert reached no one

The worker's security notice (`rada/worker/security_notice.py`) texts each `high` or `critical` security alert to
the staff it names. When it names no one, or no one it names has a phone, it texts every active super instead. It
counts `unreached` when no send was accepted: no recipient had a phone on file, or the provider refused every send.
The alert itself is in `core.security_alert` and the audit log either way; what failed is a person being told.
Examples: a guarded SMS wording changed in the staff panel (`sms_wording_changed`), a reused refresh token
(`refresh_reuse`), a forged payment callback (`payment_signature_mismatch`), or the rate limiter's `escalation`.

## Find the alert

```
ssh root@100.119.171.20
journalctl -u rada-worker -o cat --since -2h | jq -c 'select(.event // "" | startswith("security_notice."))'
```

- `security_notice.unreached` carries `event_id`, `rule`, `severity` and `recipients`, the number of people tried.
- `security_notice.no_phone` names each recipient's `user` with no phone; `security_notice.refused` names the
  provider's `code`. No phone number and no SMS text is ever logged.

## Act on the alert first

Treat it as if the SMS had arrived. The subject and the detail (a wording's old and new text) are only in the
audit row:

```
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_OWNER_DSN" -c "select * from audit.list_all('<staff actor>', null, null, null, null, 50)"
```

- `sms_wording_changed`: confirm with the editor that the change was meant. If not, revert the key in the staff
  panel (SMS wordings, Revert) and treat the editor's account as taken over (`sim-swap-takeover.md`).
- `refresh_reuse`: that session is already revoked, but the user's others are not. Read their sessions and
  sign-ins as in `sim-swap-takeover.md` Investigate, and revoke the rest if the reuse was not theirs.
- `payment_signature_mismatch` or `payment_reference_mismatch`: `money-invariant.md` and `daraja-outage.md`.

## Fix the reach

- **`no_phone` lines:** each super signs in and adds a phone (the account page, which asks for step-up). Until
  then every alert of these severities reaches no one.
- **`refused` with `blacklisted`:** Africa's Talking refuses that number for good, and the phone's own opt-in does
  not clear it. Give the super another number, or ask AT support to lift it.
- **Any other `refused` code, or `recipients` 0:** `sms-outage.md`. `recipients` 0 means no active super
  exists, which only a `radactl staff` change can cause; restore one first.

## Why it notifies and does not page

Grafana's contact points do not depend on Rada's SMS gateway or on a phone on file, so this is the one path that
still reaches the developer when the notice fails. The second person on the Page route cannot act on a security
alert, so the rule notifies the developer (`docs/ops/alerts.md`).
