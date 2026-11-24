# Rebuild the droplet from scratch

Pre-mortem 2: the droplet is gone (region incident, account compromise, deliberate rebuild after an
intrusion). The managed database is usually intact; if it is not, this runbook ends in `restore.md`. Target:
60 minutes from a fresh image to the first ACK, which is drill D7.

## Before you start

- The trackers are configured with an address. If it is the **reserved IP**, moving it to the new droplet is
  a one-click operation and the trackers reconnect by themselves. If it is the old droplet's own address,
  every tracker must be reconfigured (`setparam 2004:<ip>`), which takes days. Check which it is first.
- You need the break-glass kit: `/etc/rada/env`, the backup key, DigitalOcean access.
- Say on the board that a rebuild is in progress, so no session deploys into it mid-flight.

## Steps

1. **Create the droplet.** Ubuntu 24.04 (22.04 also supported), same region, 2 vCPU / 4 GB for a dedicated
   Rada host, SSH key added at creation. Tag it `rada-prod`.
2. **Reserved IP.** Assign the existing reserved IP to the new droplet. The trackers start knocking within a
   reconnect cycle and are refused until step 6; that is harmless and visible in `devices rejected`.
3. **Database access.** The managed cluster's trusted sources must list the **tag** `rada-prod`, not an
   address, so the new droplet is allowed immediately. If it lists an address, add the tag now and remove the
   address.
4. **Tailscale** (so you never depend on the cloud firewall again):
   ```
   curl -fsSL https://tailscale.com/install.sh | sh
   tailscale up --ssh
   ```
5. **Env file and bootstrap.**
   ```
   install -d -m 0755 /etc/rada
   # paste the encrypted env file from the kit, decrypt it into /etc/rada/env, chmod 0600
   tar -xzf rada-src.tgz -C /root/rada-src      # or git clone when egress allows
   bash /root/rada-src/deploy/bootstrap-droplet.sh
   ```
   Profile `full` on a dedicated droplet (Caddy, nftables egress allowlist, dnsmasq, Alloy, SSH hardening,
   journald caps, unattended upgrades). Profile `minimal` if the host is shared with another application.
   **For now, use `minimal` here as well.** Step 4 put Tailscale on the host. The full profile's ruleset now
   admits tailscaled and loads under a dead-man switch (`rada-firewall`), but it has not been proven on a host
   yet. Bootstrap refuses `full` while tailscaled is on the host until `host-hardening-trial.md` passes on a
   scratch droplet, so set `RADA_BOOTSTRAP_PROFILE=minimal` in the env file. After the trial, the full profile
   ends by loading the firewall, and you run `rada-firewall confirm` within 3 minutes from a new tailnet
   session.
   With `RADA_LOCAL_POSTGRES=1` it also installs PostgreSQL 16 locally; leave that off when the managed
   cluster is in use.
6. **Deploy.**
   ```
   bash /root/rada-src/deploy/deploy.sh <git-sha>
   bash /root/rada-src/deploy/deploy.sh health
   ```
   The migrator is idempotent: against the surviving database it applies nothing and records nothing.
7. **If the database was lost too**, restore now: `docs/runbooks/restore.md` section A (PITR) or C (dump),
   then re-run `deploy.sh health`.
8. **Verify** (next section), then tell the user, and record the elapsed time in `docs/ops/drills.md`.

## Verification

```
deploy/deploy.sh health
radactl ops readyz
radactl canary run
journalctl -u rada-listener -o cat -f | jq -c 'select(.msg|test("accepted|ACK"))'
curl -s 127.0.0.1:9101/metrics | grep rada_listener_sessions
curl -fsS https://api.radatrack.veripay.ke/healthz          # once DNS points at the reserved IP
systemctl list-timers 'rada-*' --no-pager
```
Trackers reconnecting and ACKing, every role ready, canary green, timers enabled (canary, backup, restore
drill). Expect a burst of buffered records and a rise in `duplicate_records_total`.

## What usually goes wrong

| Symptom | Cause | Fix |
|---|---|---|
| nothing connects on 5027 | reserved IP not moved, or cloud firewall closed | move the IP; open 5027 |
| `connection refused` to the database | trusted sources list the old address | add the `rada-prod` tag |
| pip cannot reach PyPI | the egress allowlist is on and the deploy window was not opened | `deploy.sh` opens it itself; if run by hand, `rada-egress open` then `close` |
| Caddy cannot get a certificate | DNS not pointing at the reserved IP yet | wait for DNS, then `systemctl restart caddy` |
| `python3.13: not found` | deadsnakes step skipped | re-run the bootstrap; it is idempotent |
| the bootstrap refuses | not Ubuntu 22.04 or 24.04 | create the droplet from a supported image |

## Follow-up

- Every manual step you had to invent goes into `bootstrap-droplet.sh` or this page the same day: that is the
  whole point of the drill.
- Rotate anything the old droplet held if the rebuild followed a suspected compromise: database passwords,
  provider keys, the healthchecks ping key, SSH keys. Then re-seal the break-glass kit.
- If the trackers had to be reconfigured, record which ones and add the reserved-IP check to commissioning.
