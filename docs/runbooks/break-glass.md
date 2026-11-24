# Break-glass: the sealed kit and how to use it

Plan 6.9 and pre-mortem 1 failure 5: a second trusted person holds a sealed credential set from day one, and
the kit was useless because it held keys without the knowledge to use them. This page is what goes in the kit
and the first ten commands.

Print this page and put it in the kit. Keep it accurate: a kit that disagrees with reality is worse than none.

## What is in the kit

| Item | Form | Rotated when |
|---|---|---|
| Tailscale access | the second person's own account, invited to tailnet `benson-priori@` | on person change |
| Droplet SSH | `~/.ssh/priori-prod-deploy` private key, and the note that Tailscale SSH needs no key | on key rotation |
| `/etc/rada/env` | encrypted copy (holds every database password, provider keys, the healthchecks key, the GitHub artefact token) | on every change |
| MochaHost cPanel | login and recovery codes for the account that runs both web apps | yearly |
| The two cPanel app envs (owner web, staff web) | encrypted copies of each app's Setup Node.js App variables: its `RADA_SESSION_KEY` (losing one signs that app's users out, nothing worse) and its `RADA_CLIENT_IP_KEY_ID`, `RADA_CLIENT_IP_KEY` and `RADA_CLIENT_IP_SOURCE` (the key must equal its kid's secret in `RADA_API_CLIENT_IP_KEYS`, or every web request answers 401) | on every change |
| `/etc/rada/web-owner.env`, `/etc/rada/web-office.env` | only once the web apps move to the droplet ("later" in `web-deploy-and-cutover.md`): encrypted copies, same contents as the cPanel envs | on every change |
| `RADA_TOTP_KEY` | its own row because losing it is unrecoverable, not inconvenient: it encrypts every enrolled staff authenticator secret, so without it every authenticator is undecryptable and every staff member must re-enrol. Rotating it at all needs the re-encryption job in ADR-0017 | before it is first used, then on rotation |
| `RADA_OTP_PEPPER` | its own row because without it the API refuses to start, so nobody can sign in at all, staff or owner. The value itself is not recoverable from anything else | on every change |
| Backup private key | `age` identity matching `RADA_BACKUP_AGE_RECIPIENT` | yearly |
| DigitalOcean | account recovery code and a second payment card | yearly |
| Object storage | Spaces access key and secret for the backup bucket | yearly |
| Sentry, Grafana, healthchecks, UptimeRobot | login or recovery codes | yearly |
| SMS gateway | dashboard login for top-ups | yearly |
| This page, printed | with the host addresses and the first ten commands | on every change |

Rule: if `/etc/rada/env` changes on the droplet, the kit is stale the same day. `docs/ops/dependencies.md`
has the monthly check for this.

## Facts the kit must state (they are not guessable)

- The droplet is reached over **Tailscale**: `ssh root@100.119.171.20`. Direct SSH to `164.90.218.101` times
  out because the DigitalOcean cloud firewall allowlists source addresses on port 22 and the developer's
  mobile address rotates. ICMP is dropped there, so **ping failing proves nothing**.
- The droplet is **shared**: an unrelated Business Central application serves 443. Do not stop it, do not
  reboot casually, do not install anything that takes 80 or 443.
- Rada lives in `/opt/rada` (`current`, `previous`, `releases`); its units are `rada-listener`, `rada-api` and
  `rada-worker` (go-live: `web-deploy-and-cutover.md`). `rada-web-owner` and `rada-web-office` exist only once
  the web apps move to the droplet. The legacy listener unit is `fmb-listener` with data in
  `/var/lib/fmb-listener`.
- The hosting is split. The droplet serves only `api.radatrack.veripay.ke`, through three files in the shared nginx,
  `/etc/nginx/conf.d/rada-00-log.conf` (the log format, named to load first), `rada-http.conf` and `rada-api.conf`.
  `rada-web.conf` is added only when the web apps move here. All four are installed and removed only by
  `deploy/nginx-rada.sh`.
- The two web apps (`radatrack.veripay.ke` and `office.`) run on **MochaHost cPanel**, under Setup Node.js App
  (application roots `rada/owner` and `rada/office`, Node 20). Restart, stop and env changes are made there.
  Fail-back is the previous release folder, `rada/owner.prev` and `rada/office.prev`, as in
  `web-deploy-and-cutover.md`. It is a shared host: never run load or attack tooling against it.
- Everything the API, listener and worker read at runtime is in `/etc/rada/env` (root, 0600). The web apps read
  only their own cPanel variables. Each app's client-address key must match its kid in that file's
  `RADA_API_CLIENT_IP_KEYS`.
- Nothing on the droplet is deployed by hand: `deploy/deploy.sh` does releases, `deploy.sh rollback` undoes them.
  The web release is uploaded to cPanel by hand, only from a commit whose `ci` run is green.

## The first ten commands

```
ssh root@100.119.171.20                              # 1. get in (Tailscale, no key needed)
/opt/rada/current/deploy/deploy.sh health            # 2. what is running and ready
systemctl --failed --no-pager                        # 3. anything dead
journalctl -u rada-listener -n 50 --no-pager -o cat  # 4. why
df -h /                                              # 5. disk
set -a; . /etc/rada/env; set +a; psql "$RADA_DB_LISTENER_DSN" -c 'select 1'   # 6. database reachable
/opt/rada/current/.venv/bin/radactl canary run       # 7. end to end
/opt/rada/current/deploy/deploy.sh rollback          # 8. undo the last release if it is the cause
systemctl enable --now fmb-listener                  # 9. last resort: legacy listener keeps collecting on 5027
/opt/rada/current/.venv/bin/radactl ops restore-drill --keep   # 10. prove the backups are good
```

Then the matching runbook: `listener-down.md`, `rollback.md`, `restore.md`, `database-full.md`,
`rebuild-droplet.md`.

## Using the kit is itself an event

- Tailscale SSH logins are visible in the tailnet audit log; root logins are in the journal (`LogLevel
  VERBOSE` in the hardened profile).
- Alert 30 pages on an unexpected root login or a break-glass audit row.
- The user and the developer are told the same day, with what was opened and what was done. Credentials that
  were used are rotated within a week, and the kit is re-sealed.

## Rehearsal

The second person runs drill D8 in `docs/ops/drills.md` before go-live and quarterly: reach the droplet, roll
back a release, restore a backup, using only the kit and these runbooks, with the developer watching
silently. Every question they have to ask becomes a line in a runbook. An unrehearsed kit does not count as a
mitigation.
