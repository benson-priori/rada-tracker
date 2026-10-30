# Listener down, silent, or dropping packets

Covers alerts 1 to 6: listener down, no packets in operating hours, restart loop, ACK latency, parse errors,
internal errors. This is the most expensive failure in the product: while no listener ACKs, trackers hold
records in flash and start overwriting the oldest after roughly 72 hours.

## Symptoms

- healthchecks `listener-heartbeat` missed, or UptimeRobot TCP 5027 down.
- `rada_listener_records_total` flat during operating hours (02:00 to 19:00 UTC).
- Owners report no SMS, or the dashboard shows nothing new.
- `rada_listener_internal_errors_total` climbing: the listener is up but refusing to ACK, which is correct
  behaviour under a database fault and still an emergency.

## First checks (two minutes)

```
ssh root@100.119.171.20                      # Tailscale; never the public address
deploy/deploy.sh health
systemctl status rada-listener --no-pager
ss -tlnp 'sport = :5027'
journalctl -u rada-listener -n 50 --no-pager -o cat | jq -c 'select(.level!="info")'
curl -s 127.0.0.1:9101/readyz | jq .
curl -s 127.0.0.1:9101/metrics | grep -E 'rada_listener_(connections_active|sessions|records_total|internal_errors_total|parse_errors_total)'
```

Read the answers in this order:

| Observation | Meaning | Go to |
|---|---|---|
| unit `inactive` or `activating` in a loop | the process cannot start | A |
| unit active, port not listening | bound elsewhere or crashed mid-start | A |
| `/readyz` says `db` not ok | database unreachable | B |
| active, port listening, `sessions` 0 | nothing is connecting | C |
| `sessions` normal, `internal_errors_total` climbing | ingest failing per packet | B |
| `parse_errors_total` climbing | malformed frames from one peer | D |
| ACK p95 above 1 s | database slow | B |

## A. The process will not start

```
journalctl -u rada-listener -n 100 --no-pager -o cat
systemctl show rada-listener -p NRestarts -p ExecMainStatus
```

| Cause | Fix |
|---|---|
| missing or wrong setting (`ValidationError`, `KeyError`) | compare `/etc/rada/env` with `deploy/env.example`; the break-glass kit holds the last good copy |
| database DSN wrong or role password rotated | `psql "$RADA_DB_LISTENER_DSN" -c 'select 1'` |
| port 5027 already taken (legacy unit re-enabled itself) | `ss -tlnp 'sport = :5027'`; `systemctl disable --now fmb-listener` |
| bad release (started failing right after a deploy) | `deploy/deploy.sh rollback`, then `docs/runbooks/rollback.md` |
| venv broken or Python missing | reinstall the same release: `rm /opt/rada/releases/<ref>/apps/api/RELEASE`, then `deploy/deploy.sh <ref>` (a release without its marker is fetched and installed again; with it, deploy reuses the tree as it is) |

## B. Database unreachable or slow

```
set -a; . /etc/rada/env; set +a
psql "$RADA_DB_LISTENER_DSN" -c 'select 1'
pg_isready -h 127.0.0.1 -p 5433               # local Postgres phase: Rada's own 16/rada cluster
curl -s 127.0.0.1:9101/metrics | grep rada_db_pool
```
Then `docs/runbooks/database-full.md` for disk, and the DigitalOcean database page for cluster state. Do not
"fix" this by making the listener ACK anyway: not ACKing is what keeps the data safe on the trackers.

If the managed cluster is in maintenance or failover, there is nothing to do but wait and confirm recovery;
the trackers are the buffer. Note the start and end time for the incident record.

## C. Nothing connects

```
nft list ruleset | head -40                   # full profile only; minimal profile has no firewall
getent ahostsv4 <the host the trackers are configured with>
R=/opt/rada/current/.venv/bin/radactl; A=<your staff id>
$R devices rejected --actor "$A"              # trackers knocking with an unknown IMEI
journalctl -u rada-listener -o cat | jq -c 'select(.msg|test("rejected"))' | tail -20
```

| Cause | Fix |
|---|---|
| trackers point at an old IP (droplet rebuilt without the reserved IP) | reassign the reserved IP, or push `setparam 2004:<ip>` per tracker |
| DigitalOcean cloud firewall closed 5027 | open it in the control panel |
| IMEIs not in inventory | `$R devices add --actor "$A" <IMEI> --model FMB140 --plate <PLATE>` |
| SIM data bundles expired | top up; see `docs/ops/dependencies.md` |

## D. Parse errors from one peer

```
journalctl -u rada-listener -o cat | jq -c 'select(.msg|test("dropped"))' | tail -30
```
A single peer producing a flood of malformed frames is either a broken tracker or a scanner. The per-IP cap
(`RADA_LISTENER_MAX_CONN_PER_IP`, default 20) already limits it. If it is a scanner, block the address at the
DigitalOcean firewall; if it is a tracker, note the IMEI and schedule a swap. Do not relax the frame
validation.

## Verification

```
deploy/deploy.sh health
radactl canary run
curl -s 127.0.0.1:9101/metrics | grep rada_listener_records_total     # climbing again
journalctl -u rada-listener -o cat -f | jq -c 'select(.msg|test("ACK"))'
```
Within one tracker reconnect cycle (30 to 120 s) ACK lines should resume, with a burst of buffered records.
Expect `duplicate_records_total` to rise during the burst: that is the dedupe working.

## Follow-up

- Record start, end and cause in `docs/ops/drills.md` if it was a drill, or in the incident notes if real.
- If the trigger was a deploy, the rollback runbook's follow-up applies too.
- If the cause was a missing alert or a step not written down, add it here the same day.
