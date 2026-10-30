# M-Pesa feed delayed or broken (Daraja outage)

Alerts 11 and 12. Pre-mortem 1 (plan 9.2) failure 6: Safaricom delayed callbacks by three hours, every trip
was flagged as unpaid, and managers phoned crews wrongly. The product's job during an outage is to **hold
alerts, not to guess**.

## Symptoms

- `rada_payment_feed_lag_seconds` above an hour for a shortcode while its vehicles are clearly working.
- Payments stop arriving in the inbox but trips keep closing.
- Owners say "the money went through but Rada says no payment".

## First checks

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
curl -s 127.0.0.1:9103/metrics | grep -E 'rada_payment_feed_lag_seconds|rada_payment_inbox_to_matched'
journalctl -u rada-api -n 100 --no-pager -o cat | jq -c 'select(.route|test("mpesa|c2b"))' | tail -20
journalctl -u rada-worker -n 100 --no-pager -o cat | jq -c 'select(.level!="info")' | tail -20
```

Distinguish the four cases; they have different fixes and only one is ours:

| Observation | Case |
|---|---|
| no requests at all reaching `/mpesa/c2b/...` in the API log | A, Safaricom is not calling us |
| requests arriving but answered non-200 or slowly | B, our inbox is broken |
| requests arriving and stored, nothing matched | C, the matcher or the worker is behind |
| requests arriving for an unknown shortcode or a bad path | D, registration or a forgery attempt |

## A. Safaricom is not calling us

Ours to confirm, not to fix:

```
curl -fsS https://api.radatrack.veripay.ke/healthz          # we are reachable from outside
openssl s_client -connect api.radatrack.veripay.ke:443 -servername api.radatrack.veripay.ke </dev/null 2>/dev/null | openssl x509 -noout -dates
```
If we are reachable with a valid certificate, the delay is upstream. Then:

1. Confirm the hold is working: no "no payment" SMS must be going out for the affected shortcodes while the
   feed is lagging. Check `rada_sms_total` and the alerts table in the database.
2. Tell the owners once, in plain words: payments are delayed at Safaricom, trips are still being counted,
   nothing is lost. One message, not one per trip.
3. Watch for the catch-up burst. When Safaricom replays, `TransID` uniqueness makes it idempotent and the
   matcher binds each payment by `TransTime`, not arrival time, so late payments still land on the right trip.

## B. Our inbox is broken

The inbox contract is: validate the source, persist the raw body, answer `ResultCode 0` within a second,
do nothing else inline. If we are answering slowly or with an error, Safaricom retries and may disable the
URL.

```
journalctl -u rada-api -o cat | jq -c 'select(.route|test("mpesa")) | {ts,status,seconds:.duration_ms}' | tail
systemctl status rada-api --no-pager
curl -s 127.0.0.1:9102/readyz | jq .
```
Fix: restore the API (`docs/runbooks/listener-down.md` section A for the same causes), or roll back the
release that slowed it (`docs/runbooks/rollback.md`). Never "fix" it by answering before persisting: a
payment accepted and lost is money lost.

## C. Nothing is matched

The inbox is append-only and the matcher is a worker consumer, so a backlog here delays but never loses:
`docs/runbooks/worker-backlog.md`. Verify with the invariant job rather than by eye
(`docs/runbooks/money-invariant.md`).

## D. Unknown shortcode or bad path

A callback for a shortcode we do not know, or on a path whose secret does not match, is either a stale
registration or a forgery attempt (plan 9.3 vector 1). It is logged and rejected; it must never create a
payment. Check the registration with Ops, and if the volume is significant treat it as an attack: note the
source addresses and tell the security track.

## Verification

```
curl -s 127.0.0.1:9103/metrics | grep rada_payment_feed_lag_seconds     # falling
psql "$RADA_DB_WORKER_DSN" -c "select * from core.events_backlog()"
radactl canary run
```
Feed lag back under the threshold, inbox and payment counts equal for the day (money invariant green), no
retrospective flood of SMS.

## Follow-up

- Record the outage window; trips flagged during it are reviewed before anyone acts on them.
- If owners were told, tell them it is resolved too.
- If the hold did not work and alerts went out wrongly, that is a bug with customer cost: file it for the app
  session the same day and add a regression test.
