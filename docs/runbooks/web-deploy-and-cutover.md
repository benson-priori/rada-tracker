# Go-live: the API on the droplet, the web apps on MochaHost, and the tracker cut-over

> **Superseded for the first deploy (the user, 2026-10-30 night): "droplet for all now".** MochaHost's reseller
> is full, so both web apps run on the droplet beside the API. Follow the droplet sections below, with:
> - `RADA_UNITS` including `rada-web-owner` and `rada-web-office`;
> - `/etc/rada/web-owner.env` and `web-office.env`, each with its own session key and its client-address key
>   (`RADA_CLIENT_IP_SOURCE=x-real-ip`, since nginx sets it);
> - `nginx-rada.sh install web` after `install`;
> - all three names as A records to 164.90.218.101;
> - steps 1 to 3 of "Later: the web apps onto the droplet" folded in.
>
> Skip the MochaHost sections and the client-address window step's MochaHost parts. The deploy is run by the
> ops session with the user's go-ahead (same night); the user does only the token, the Africa's Talking key,
> the WHM DNS edits, the staff password and TOTP, and the phone sign-in. Node ships inside the CI artefact, so
> nothing is installed for it. A full rewrite of this page follows the deploy.

Sprint Z's deploy, split across two hosts (the user, 2026-10-30: "mochahost now, droplet for api now, droplet for
all later"):
- **The droplet** runs `api.radatrack.veripay.ke` behind its existing nginx, plus the tracker listener, the worker
  and PostgreSQL. In the same deploy the live trackers move from the legacy `fmb-listener` to `rada-listener` on
  port 5027, with a one-command way back.
- **MochaHost** (the user's reseller cPanel) runs the two web apps as cPanel Node.js apps:
  `radatrack.veripay.ke` (owner web) and `office.radatrack.veripay.ke` (staff web). Both come from the same CI
  artefact that the droplet would use later.

**Every command on this page is the user's to run.** No session runs a deploy, writes on either host or pushes.
Time budget: the preparation spreads over a day (DNS needs time to propagate), and the window itself takes about
40 minutes, including the client-address check and the fail-back rehearsal. Tracker data loss: none. A Teltonika
keeps its records in flash until a listener acknowledges them, so a switch costs delay, not data.

## What is special about each host

The droplet:
- `164.90.218.101`, reached over Tailscale (`ssh root@100.119.171.20`), is **shared**. nginx serves the
  unrelated Business Central application on 80 and 443. Rada adds two files to that nginx,
  `/etc/nginx/conf.d/rada-http.conf` and `rada-api.conf`. `deploy/nginx-rada.sh` runs `nginx -t` before every
  reload and puts a refused file back, so Business Central only ever sees a reload of a valid config.
- **2 GB, no resize** (the user, 2026-10-30: no extra cost). Every Rada unit has a `MemoryMax`: the listener 256M,
  the API and the worker 512M each. Each unit's `OOMScoreAdjust` makes the kernel kill a Rada process before
  Business Central, the listener last. A swap file absorbs peaks. If memory proves too tight after go-live, the
  resize goes back to the user as a cost decision.
- **The database is a dedicated PostgreSQL 16 cluster on the droplet**, `16/rada` on 127.0.0.1:5433 (the
  bootstrap's `minimal` profile and `deploy/local-postgres.sh`; the user's choice, 2026-10-30). The `main`
  cluster on 5432 serves other production apps: Rada never writes its config, restarts it or adds roles to it,
  and restarts only `postgresql@16-rada`, never the umbrella `postgresql` unit. Memory checks count both
  clusters. A managed cluster is billed, so it stays out until the user chooses it.
- The legacy stack is never modified: `/var/lib/fmb-listener/records.jsonl` and the `fmb-listener` unit stay on
  disk, and the fail-back simply starts that unit again.

MochaHost:
- A shared cPanel account. Its Node.js apps run under Passenger, inside the account's LVE limits (memory, CPU,
  processes; cPanel's Resource Usage shows them). A shared host is never a target for load tests or scanners.
- **Node 20.x, at least 20.9.0** (Next 16's floor). **Confirm the exact minor in cPanel's "Setup Node.js App"
  version list.** CI's `frontend` job starts both packed servers on that Node line before it uploads the
  artefact; the pinned version in `ci.yml` must be the minor cPanel offers. Node 20 reached end of life on
  2026-04-30 and gets no security fixes, so if the list offers Node 22 or 24, use that instead and pin CI to it.
- Every web visitor reaches the API from MochaHost's one shared address. So each web app signs the browser's
  address (`X-Rada-Client-IP` with `X-Rada-Client-Sig`), and the API trusts it only when the signature
  verifies. The signing secret is shared between the droplet's env and that app's cPanel env, and nowhere else.
- Each web app sends its own HSTS and nonce CSP, so MochaHost adds no headers.

## Before the window (laptop, GitHub and cPanel)

1. **The two web domains in cPanel.** Domains, Create A New Domain: `radatrack.veripay.ke`, then
   `office.radatrack.veripay.ke`. Untick "share document root". Note the account's shared IP address from the
   cPanel home page's General Information panel: `<mocha ip>` below.
2. **DNS.** At veripay.ke's DNS:
   - `api.radatrack` A `164.90.218.101` (the droplet);
   - `radatrack` A `<mocha ip>`, and `office.radatrack` A `<mocha ip>`.

   Check from the laptop: `nslookup api.radatrack.veripay.ke` answers `164.90.218.101`, and the other two answer
   `<mocha ip>`. Ports 80 and 443 are already open on the droplet, since Business Central uses them.
3. **The release: push the branch, then a `release-` tag.** CI builds the web artefact only for a push to `main`
   or a `release-*` tag. The tag needs no merge, so use it. First check that Actions storage has room: Settings,
   Billing, Actions storage; delete old artefacts if it is full, or the upload fails. Then, from the laptop, with
   the release committed on `feat/frontend`:
   ```
   git push origin feat/frontend
   git tag release-<yyyy-mm-dd>
   git push origin release-<yyyy-mm-dd>
   git rev-parse "release-<yyyy-mm-dd>^{commit}"     # the full SHA: <sha> in every command below
   ```
   The tag's CI run uploads `rada-web-<sha>`, kept for 14 days. A push of the branch alone runs CI but uploads
   nothing.

   **Only a green commit ships, on both hosts.** Wait until the tag's whole run has finished, then check it:
   ```
   gh run list --repo Benson-Kim/rada-tracker --commit <sha> --workflow ci --event push --json conclusion --jq '.[].conclusion'
   ```
   It must print `success`. Without `gh`: the run's page in GitHub Actions shows a green tick and "Success", with
   every job green. Anything else (failure, cancelled, still running) means the commit does not ship: fix it and
   tag a new commit.
   - On the droplet, deploy.sh asks GitHub the same question before it clones, and refuses with
     `no green CI run for <sha>`.
   - On MochaHost, nothing asks for you, so this check is the gate. CI's `web-release-guard` job also deletes
     the artefact of any run where a job fell short. But it runs last, so an artefact that exists proves nothing
     until the run has finished green.
4. **A read-only token for CI's answers.** Every droplet deploy from git needs it, for the green-CI check (and,
   later, the web artefact). GitHub, Settings, Developer settings, Fine-grained tokens, Generate:
   - Resource owner `Benson-Kim`, only the repository `rada-tracker`.
   - Repository permissions: **Actions: Read-only**, nothing else (Metadata is added by GitHub).
   - Expiry: 90 days. Write the date in `docs/ops/dependencies.md`.
5. **Africa's Talking.** The live username, its API key and the approved sender ID, for sign-in codes. The first
   deploy (2026-10-30) runs on AT's **sandbox**, because the user has only sandbox access so far:
   `RADA_AT_ENVIRONMENT=sandbox`, `RADA_AT_USERNAME=sandbox`, the sandbox API key, and no sender ID. Texted codes
   then appear in AT's simulator, not on phones. Going live means setting the three secrets again,
   `RADA_AT_ENVIRONMENT=production`, and a restart of the API and worker.

## On the droplet, once (root over Tailscale)

### 1. Swap file (2 minutes)

```
swapon --show                       # anything listed means swap exists: skip to step 2
fallocate -l 2G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
printf 'vm.swappiness=10\n' > /etc/sysctl.d/90-rada-swap.conf
sysctl -p /etc/sysctl.d/90-rada-swap.conf
free -m                             # the Swap line shows about 2047 total
```

### 2. The source tree, from GitHub (5 minutes)

The droplet clones from GitHub directly. Never copy the tree over the laptop's link (about 5 KB/s).

```
ssh-keygen -t ed25519 -N '' -C rada-droplet-deploy -f /root/.ssh/rada_deploy
cat /root/.ssh/rada_deploy.pub
```
Add that key on GitHub: the repository, Settings, Deploy keys, Add deploy key, **read-only** (leave write
access unticked). Then:
```
printf 'Host github.com\n  IdentityFile /root/.ssh/rada_deploy\n  IdentitiesOnly yes\n' >> /root/.ssh/config
ssh -T git@github.com               # "successfully authenticated ... does not provide shell access"
git clone git@github.com:Benson-Kim/rada-tracker.git /root/rada-src
git -C /root/rada-src checkout <sha>
```
If `/root/.ssh/config` already has a `Host github.com` block, put the `IdentityFile` line in that block instead.

### 3. The env file (15 minutes)

If `/etc/rada/env` does not exist yet, the first test drive never ran here. Create the file and bootstrap:
```
install -d -m 0755 /etc/rada
cp /root/rada-src/deploy/env.example /etc/rada/env && chmod 0600 /etc/rada/env
```
Edit `/etc/rada/env` and set these lines. Leave the `RADA_DB_*_DSN` lines empty on a new file; the bootstrap
fills them in.
```
RADA_BOOTSTRAP_PROFILE=minimal
RADA_LOCAL_POSTGRES=1
RADA_REPO=git@github.com:Benson-Kim/rada-tracker.git
RADA_UNITS='rada-listener rada-api rada-worker'
RADA_LEGACY_UNIT=fmb-listener
RADA_ENVIRONMENT=production
RADA_ARTEFACT_REPO=Benson-Kim/rada-tracker
RADA_ARTEFACT_TOKEN=<the token from "before the window", step 4>
RADA_WEB_APP_URL=https://radatrack.veripay.ke
RADA_API_HOSTNAME=api.radatrack.veripay.ke
RADA_MAP_STYLE_URL=https://tiles.openfreemap.org/styles/liberty
RADA_API_CLIENT_IP_KEYS=owner-1:<owner secret>,office-1:<office secret>
RADA_SMS_WORDING_GUARDED_WRITES=false
RADA_AT_ENVIRONMENT=production
RADA_AT_USERNAME=<live username>
RADA_AT_API_KEY=<live key>
RADA_SMS_SENDER_ID=<approved sender>
RADA_GEOCODER=none
RADA_PAYMENT_SOURCES=fake
```
- Generate `RADA_OTP_PEPPER`, `RADA_TOTP_KEY`, `RADA_SMS_WEBHOOK_SECRET` and `RADA_PII_HASH_KEY` with the commands
  in the file's comments.
- Generate the two client-address secrets here, one per web app, and paste each into the line above:
  ```
  openssl rand -base64 48 | tr '+/' '-_'      # run twice: the owner secret, then the office secret
  ```
  Each one also goes into its web app's cPanel env (MochaHost step 3), so keep this terminal open until then, and
  run `clear` afterwards. Never put either in the repository, a chat or a `NEXT_PUBLIC_*` name.
- Delete any `RADA_SOURCE_DIR` line. The deploy then checks CI is green for the commit, clones by commit, and
  checks that the checkout is that commit.
- `RADA_UNITS` has no `rada-web-*` unit: the web apps run on MochaHost. deploy.sh's web steps stay inert.
- `RADA_MAP_STYLE_URL`: the owner web on MochaHost carries a copy in its cPanel env, which must be the same
  value. Change both together; the release review compares them.
- `RADA_GEOCODER=none` (adapters, 2026-10-30) gives no place name, so screens fall back to zone names and
  coordinates. No Nominatim runs on this host, and `fake` would show owners invented names such as
  "Grid R00123 C00456". The `none` geocoder landed on 2026-10-30 (adapters-5). It makes no outbound call, and the
  Nominatim, rate, cache-TTL and Google lines are ignored under it. A release older than that stops at
  `deploy.sh check` with `RADA_GEOCODER is not a known adapter`, before anything changes, so never work around it
  with another value.
- `RADA_PAYMENT_SOURCES=fake` (adapters, 2026-10-30) is inert in this release. No API route takes a payment
  webhook, and the fake's statement pull reads an empty in-process list, only for paybills, of which there are
  none at launch. The worker needs one source named. A `none` source comes after the deploy.
- A setting the API refuses names its rule, never its value (`hide_input_in_errors`, ops-and-security-3), so a
  mistyped secret does not end up in journald.

If the file is new, bootstrap once. It installs Python 3.13, the `rada` user, `/opt/rada`, and PostgreSQL 16 on
127.0.0.1 with its DSNs:
```
bash /root/rada-src/deploy/bootstrap-droplet.sh
pg_isready -h 127.0.0.1 -p 5433     # accepting connections (Rada's 16/rada cluster)
```
Put an encrypted copy of `/etc/rada/env` in the break-glass kit today.

### 4. The certificate and the API site (5 minutes, after DNS answers)

```
command -v certbot || apt-get install -y certbot
bash /root/rada-src/deploy/nginx-rada.sh install
```
`install` with no argument is the API alone. What happens:
1. The port-80 site goes in (the ACME webroot plus a redirect), after `nginx -t` passes and nginx reloads.
2. certbot issues one certificate, `api.radatrack.veripay.ke`, for that one name. Its renewal reloads nginx. The
   web names are not on it: their DNS points at MochaHost, which issues their certificates.
3. The API's https site goes in, again after `nginx -t` passes.

Check:
- `curl -sI https://api.radatrack.veripay.ke/` answers `502` with a `strict-transport-security` header (nothing
  listens on 8000 yet).
- Business Central opens as usual.
- `certbot renew --dry-run` succeeds.

### 5. The dry run (10 minutes, any day before the window)

```
bash /root/rada-src/deploy/deploy.sh check <sha>
```
It checks CI is green for the commit, installs the release beside anything current, runs `radactl ops env-check`,
lints the database tree and runs `nginx -t`. It migrates, switches and restarts nothing; `fmb-listener` keeps
serving. It ends with `dry run passed for <sha>`. The release stays installed, so the deploy in the window skips
the download.

## On MochaHost, once (cPanel, any day before the window, after DNS answers)

### 1. The certificates (5 minutes)

- SSL/TLS Status: tick both domains and press Run AutoSSL. Both turn green within a few minutes.
- Domains: switch on Force HTTPS Redirect for both.

### 2. The release onto the host (15 minutes)

1. Check the run is green ("before the window", step 3). Then, on the run's page in GitHub Actions, under
   Artifacts, download `rada-web-<sha>`. It is a zip holding `rada-web-<sha>.tar.gz` and its `.sha256`.
2. On the laptop, in Git Bash, in the download folder (relative paths only; Git Bash's tar reads `C:/` as a
   remote host):
   ```
   unzip rada-web-<sha>.zip
   sha256sum -c rada-web-<sha>.tar.gz.sha256      # rada-web-<sha>.tar.gz: OK
   ```
   Anything but `OK` means a damaged or wrong file: download it again, never upload it.
3. cPanel File Manager: create `rada/incoming` in the home directory (not under `public_html`), and upload
   `rada-web-<sha>.tar.gz` into it.
4. cPanel Terminal (or SSH):
   ```
   cd ~/rada && rm -rf staging && mkdir staging && tar -C staging -xzf incoming/rada-web-<sha>.tar.gz
   grep -x 'release=<sha>' staging/MANIFEST       # prints the line; nothing printed means the wrong artefact: stop
   mv staging/owner owner && mv staging/office office && rm -rf staging incoming/*
   ls owner/apps/web/owner/server.js office/apps/web/office/server.js
   ```
   The artefact's Linux `node` binary is not used here (cPanel provides Node), so it goes with `staging`.
   If Terminal is not offered, use File Manager's Extract on the tarball and move the two folders the same way.

### 3. The two Node.js apps (15 minutes)

Setup Node.js App, Create Application, once per app:

| Field | Owner web | Staff web |
|---|---|---|
| Node.js version | 20.x as confirmed above | the same |
| Application mode | Production | Production |
| Application root | `rada/owner` | `rada/office` |
| Application URL | `radatrack.veripay.ke`, path empty | `office.radatrack.veripay.ke`, path empty |
| Application startup file | `apps/web/owner/server.js` | `apps/web/office/server.js` |

Environment variables, added in the same form:

| Name | Owner web | Staff web |
|---|---|---|
| `NODE_ENV` | `production` | `production` |
| `NEXT_TELEMETRY_DISABLED` | `1` | `1` |
| `RADA_API_BASE_URL` | `https://api.radatrack.veripay.ke` | the same |
| `RADA_WEB_ORIGIN` | `https://radatrack.veripay.ke` | `https://office.radatrack.veripay.ke` |
| `RADA_SESSION_KEY` | its own `openssl rand -hex 32` | its own, never the owner's |
| `RADA_CLIENT_IP_KEY_ID` | `owner-1` | `office-1` |
| `RADA_CLIENT_IP_KEY` | the owner secret from droplet step 3 | the office secret |
| `RADA_CLIENT_IP_SOURCE` | `x-forwarded-for-last` (checked in the window, step 4) | the same |
| `RADA_MAP_STYLE_URL` | exactly the droplet's value | not set |

- Generate each `RADA_SESSION_KEY` in cPanel Terminal or on the laptop (`openssl rand -hex 32`, 64 hex
  characters), then `clear`.
- Never press "Run NPM Install". The standalone tree already holds the modules it needs, and an install would
  fetch from npm on the host.
- **Passenger and the port:** Passenger starts `server.js` and takes over the first `listen()` it makes, so the
  app needs no `PORT` or `HOSTNAME`. Confirm it at the check below. If cPanel shows "Web application could not be
  started", open the log it names (or `stderr.log` in the app root): a config error names the variable.
- If the account's LVE memory limit kills the app (Resource Usage shows memory faults), add
  `NODE_OPTIONS=--max-old-space-size=256`, or a size below the limit, and restart.
- Press Restart on each app, then check from the laptop:
  ```
  curl -s https://radatrack.veripay.ke/api/health/ready            # {"status":"ready",...}
  curl -s https://office.radatrack.veripay.ke/api/health/ready
  curl -sI https://radatrack.veripay.ke/ | grep -i strict-transport  # the app's own HSTS
  ```
  `not_ready` (503) means a variable above is missing or malformed. The pages load, but nothing that needs the
  API works until the window.

Put encrypted copies of both apps' env (the table's values) in the break-glass kit today.

## The window (about 40 minutes, a quiet hour the user approves)

1. Baseline:
   - `systemctl is-active fmb-listener` says active;
   - `free -m`;
   - the legacy dashboard shows fresh positions.
2. Deploy the droplet:
   ```
   bash /root/rada-src/deploy/deploy.sh <sha>
   ```
   In order:
   1. The env checks run, then `radactl db init`, `db lint` and `db migrate`.
   2. `fmb-listener` is stopped and disabled, and `rada-listener` takes port 5027.
   3. `rada-api` and `rada-worker` start one by one, each gated on its readiness.

   If any unit is not ready within `RADA_READY_TIMEOUT`, the script stops every Rada unit, starts `fmb-listener`
   again and exits 1, naming the unit and printing its journal.
3. **The first staff user**, for the office web. Only `radactl staff create`, `staff password` and `staff totp`
   give a staff user a password and an authenticator (adapters-3, Z7b). Run them as root, with the env loaded.
   The env must carry the API's own `RADA_TOTP_KEY` (otherwise sign-in cannot decrypt the secret) and
   `RADA_BREACHED_PASSWORD_CHECKER=hibp`; the password check calls api.pwnedpasswords.com and fails closed.
   ```
   set -a; . /etc/rada/env; set +a
   R=/opt/rada/current/.venv/bin/radactl
   $R staff create --email <email> --name "<name>" --role super --actor bootstrap   # prints: created staff user <id> (super)
   $R staff password <id> --actor bootstrap    # type it twice at the hidden prompt; never pipe it in
   $R staff totp <id> --actor bootstrap        # prints the otpauth:// URI once: add it to the authenticator app
   clear
   ```
   - Password rules: 12 to 128 characters, not containing the email's name part, not in a known breach.
     `the password was NOT set: the check fails closed` means HIBP was unreachable; retry when it is reachable.
   - Running `staff totp` again needs `--replace`, and the old app code stops working.
   - Sign in at https://office.radatrack.veripay.ke with the email, the password and the app code.
   - Then disable the bootstrap actor: `$R staff disable bootstrap --actor <id>`. Until it runs, the bootstrap
     counts as one of the two allowed supers, so a second real super is refused. Afterwards every
     `--actor bootstrap` is refused (`actor_disabled`). The last active super cannot be disabled (`last_super`).
   - Later staff: `staff create ... --actor <super id>`, then `password` and `totp` with the same `--actor`. A
     staff user may set their own password with `--actor <own id>`. Each password or TOTP set by someone else
     raises a medium `staff_trust_reset` alert and restarts that user's 72-hour money cooling, by design.

   adapters-3's commands, 2026-10-30. ops-and-security-3's security review of them is pending.
4. **The client address check. Stop if it is wrong.** The web apps sign whatever address MochaHost's front proxy
   hands them, so if the proxy passes a visitor's own header through, anyone could choose their address.
   1. In a separate browser profile, install a header extension (ModHeader, for example) and set
      `X-Real-IP: 198.51.100.1` and `X-Forwarded-For: 198.51.100.2`.
   2. Sign in at https://radatrack.veripay.ke as the first owner. The code arrives by SMS, or on the AT sandbox
      in AT's simulator: open the simulator for the owner's phone number and read the code there.
   3. Open the account's sessions list. The address recorded for this session must be the laptop's public
      address (search "what is my IP" in the normal profile).
   4. If it shows `198.51.100.1` or `198.51.100.2`, or MochaHost's own address: in cPanel, set both apps'
      `RADA_CLIENT_IP_SOURCE` to `x-real-ip`, restart both, sign out, and repeat 2 and 3.
   5. If neither source records the real address, **stop**. Press Stop App on both web apps in cPanel and tell
      ops-and-security-3. The droplet can keep serving the trackers; no owner uses the web until this is fixed.

   Afterwards, remove the extension's headers and sign out of that session.
5. Verify, in this order:
   - `bash /root/rada-src/deploy/deploy.sh health`: all three units are ready.
   - `ss -tn 'sport = :5027' | tail -n +2 | wc -l` climbs towards the number of trackers within a few minutes.
     `journalctl -u rada-listener -o cat -n 50` shows their records.
   - The web apps: https://radatrack.veripay.ke and https://office.radatrack.veripay.ke. Sign in, and the live
     map shows the vehicles moving.
   - The map style is the same on both hosts. On the laptop, `curl -sI https://radatrack.veripay.ke/ | grep -io
     'connect-src[^;]*'` names one map origin; on the droplet, `grep '^RADA_MAP_STYLE_URL=' /etc/rada/env` must
     start with that same origin. If they differ, the browser blocks the map: copy the droplet's value into the owner
     app's cPanel env and restart it.
   - Droplet memory:
     - `free -m`;
     - `systemctl show -p MemoryCurrent rada-listener rada-api rada-worker`;
     - `journalctl -k --since -30min | grep -i oom` prints nothing.
   - MochaHost: Resource Usage shows no memory faults.
   - Business Central still opens.
6. **Rehearse the fail-back once** (the release gate asks for it), now that everything is verified:
   ```
   time bash /root/rada-src/deploy/deploy.sh rollback      # "fmb-listener is serving port 5027 again"
   ```
   Check that the legacy dashboard shows fresh positions, then deploy again:
   ```
   bash /root/rada-src/deploy/deploy.sh <sha>               # reuses the installed release; migrations are no-ops
   ```
   Repeat the checks in step 5, then record both durations under Log below. Positions sent during the rehearsal
   land in `records.jsonl`, not in Rada, so Rada's history has a gap of a few minutes.

## Fail-back at any time

The droplet:
```
bash /opt/rada/current/deploy/deploy.sh rollback
```
- Before any second release exists, this stops every Rada unit and puts `fmb-listener` back on 5027. The API
  answers 502, so the web apps show errors, which is harmless; the owners use the legacy dashboard.
- After a second release exists, it switches back to the previous Rada release instead.
- To take Rada's sites out of nginx entirely: `bash /root/rada-src/deploy/nginx-rada.sh remove`.

MochaHost:
- To take the web apps offline: Stop App on each, in Setup Node.js App.
- A later web release keeps the one before it beside it. Unpack the new one into `staging` as in MochaHost step
  2, then `rm -rf owner.prev office.prev && mv owner owner.prev && mv office office.prev`, move the new folders
  in, and restart both apps. To go back: move `owner.prev` and `office.prev` back into place and restart.
- Ship web and API releases from the same commit, so the web never calls an API it was not built for.

A DigitalOcean snapshot is not a fail-back here. Restoring one rewinds Business Central too, so it is a last resort
that needs Business Central's owner's agreement. Snapshots are billed (about $0.06 per GB per month), so take
one only if the user wants it, just before the window, and delete it after a week.

## When it fails

| Symptom | Cause | Action |
|---|---|---|
| `nginx-rada.sh install` stops at certbot | `api.radatrack` does not answer `164.90.218.101` yet, or the port-80 site was refused | check `nslookup`; the port-80 site is harmless left in place; run `install` again |
| `set RADA_ARTEFACT_REPO and RADA_ARTEFACT_TOKEN` | droplet step 3 skipped | add both lines; every deploy from git needs them |
| `no green CI run for <sha>` | a CI job failed on that commit, or the run has not finished | fix and push a new commit and tag, or wait for the run; never deploy around it |
| `curl: (22) ... 401` or `403` during the CI check | the token expired, or lacks Actions: read on `rada-tracker` | issue a new token ("before the window", step 4) and update `RADA_ARTEFACT_TOKEN` |
| `RADA_GEOCODER is not a known adapter; valid: ...` | the release predates adapters' `none` geocoder | deploy a commit that has it; do not switch to `fake` |
| `rada-api is not ready` | a missing secret (`RADA_OTP_PEPPER`, `RADA_TOTP_KEY`), Africa's Talking credentials, or a malformed `RADA_API_CLIENT_IP_KEYS` | the script already fell back; fix `/etc/rada/env` and deploy again |
| No `rada-web-<sha>` under the run's Artifacts | the run is not finished, a job failed (the guard deleted it), the commit has no `release-*` tag, or 14 days passed | wait, or fix and tag a new commit |
| AutoSSL fails for a web domain | its DNS does not answer `<mocha ip>` yet | check `nslookup`, then run AutoSSL again |
| "Web application could not be started" | a missing or malformed variable; the app's log names it | fix it in Setup Node.js App and restart |
| `/api/health/ready` answers `not_ready` | the same | the same |
| Every web sign-in or request answers 401 for the address check | the app's `RADA_CLIENT_IP_KEY` differs from the droplet's secret for its kid | copy the secret again, restart the app |
| The sessions list shows a made-up or MochaHost's address | the front proxy does not set the chosen header | window step 4; stop if neither source holds |
| OOM kills in `journalctl -k` | the 2 GB is too tight | fail back if the tracker listener is the one killed; the resize goes to the user as a cost decision |

## After go-live

- `RADA_SMS_WORDING_GUARDED_WRITES` stays `false` until the consumer that reports a guarded wording change is
  deployed.
- Watch droplet memory for 48 hours (`free -m`, the OOM grep above). If swap stays above about 1 GB, raise it with
  the user. Watch MochaHost's Resource Usage for the same period.
- Refresh the break-glass kit after any change to `/etc/rada/env` or either app's cPanel env.
- Rotate a client-address secret by adding the new kid beside the old in `RADA_API_CLIENT_IP_KEYS` (deploy), then
  switching that web app's `RADA_CLIENT_IP_KEY_ID` and `RADA_CLIENT_IP_KEY` (restart), then dropping the old kid.
- Open decisions for the user:
  - off-site backups: `RADA_BACKUP_REMOTE`, where Spaces is billed;
  - a real geocoder (a self-hosted Nominatim needs more memory than this host has; Google is billed per request).

## Later: the web apps onto the droplet ("droplet for all later")

Everything for it stays in the repository: the `rada-web-owner` and `rada-web-office` units, deploy.sh's web
steps (the artefact fetch, its checksum and commit checks, the per-app env files, readiness on 3000 and 3001), and
`deploy/nginx/rada-web.conf`. When the user decides:
1. Create `/etc/rada/web-owner.env` and `/etc/rada/web-office.env` (root 0600): `RADA_WEB_ORIGIN` and a fresh
   `RADA_SESSION_KEY` each. `RADA_MAP_STYLE_URL` stays only in `/etc/rada/env`, and deploy.sh copies it for the
   owner web.
2. Add both units to `RADA_UNITS`, then `deploy.sh check <sha>` and `deploy.sh <sha>`.
3. Point `radatrack` and `office.radatrack` at `164.90.218.101`, then `nginx-rada.sh install web` for their
   certificate and sites.
4. Stop both apps on MochaHost once the droplet serves them.

Check memory first: the two web units add up to 512M of caps on the 2 GB host.

## Log

| Date | Release | Deploy took | Rollback took | Redeploy took | Notes |
|---|---|---|---|---|---|
| 2026-10-30 | (none yet) | | | | Pre-window, ops-and-security-4. B2: the repo holds 0 Actions artefacts, so nothing deleted. E11: a 2 GB `/swapfile` already existed. E12: `/root/.ssh/rada_deploy` created on the droplet; adding it as a read-only GitHub deploy key was blocked by the classifier, so the user does it. E13: `/etc/rada/env`, `web-owner.env` and `web-office.env` written (root 0600). Secrets were generated on the droplet and never printed. `RADA_ARTEFACT_TOKEN`, `RADA_AT_USERNAME`, `RADA_AT_API_KEY` and `RADA_SMS_SENDER_ID` wait for the user, through `/root/rada-set-secret.sh`. DNS: the registry delegates veripay.ke to ns1-4.mysecurecloudhost.com, but the zone's NS records name Cloudflare (REFUSED). |
