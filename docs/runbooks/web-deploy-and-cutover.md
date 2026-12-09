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
  unrelated Business Central application on 80 and 443. Rada adds its files to that nginx's `conf.d`:
  `rada-00-log.conf` (the log format, named to load first), `rada-http.conf`, `rada-api.conf` and, with the web apps,
  `rada-web.conf`. `deploy/nginx-rada.sh` runs `nginx -t` before every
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
3. **The release: push the branch, then a `release-` tag.** CI publishes the web release only for a push to
   `main` or a `release-*` tag, and only once every job passed. The tag needs no merge, so use it. The build goes
   from job to job through the Actions cache and is published as a GitHub prerelease, so it never counts toward the
   account's Actions storage. Then, from the laptop, with the release committed on `feat/frontend`:
   ```
   git push origin feat/frontend
   git tag release-<yyyy-mm-dd>
   git push origin release-<yyyy-mm-dd>
   git rev-parse "release-<yyyy-mm-dd>^{commit}"     # the full SHA: <sha> in every command below
   ```
   The tag's CI run uploads `rada-web-<sha>.tar.gz` and its `.sha256` to the prerelease `web-builds`, each
   labelled `run <run id> attempt <n>`. Only the two newest commits' builds are kept; each new one deletes the
   older ones. A push of the branch alone runs CI but publishes nothing. CI creates `web-builds` once, on the
   default branch: GitHub refuses CI a new release on a commit that changes a workflow file unless a branch points
   at it, which a release tag's commit usually lacks.

   **Only a green commit ships, on both hosts.** Wait until the tag's whole run has finished, then check it:
   ```
   gh run list --repo Benson-Kim/rada-tracker --commit <sha> --workflow ci --event push --json conclusion --jq '.[].conclusion'
   ```
   It must print `success`. Without `gh`: the run's page in GitHub Actions shows a green tick and "Success", with
   every job green. Anything else (failure, cancelled, still running) means the commit does not ship: fix it and
   tag a new commit.
   - On the droplet, deploy.sh asks GitHub the same question before it clones, and refuses with
     `no green CI run for <sha>`.
   - On MochaHost, nothing asks for you, so this check is the gate. CI's `web-release-guard` job runs last and
     publishes the build only when every other job passed, so a run where a job fell short publishes nothing.
4. **A read-only token for CI's answers.** Every droplet deploy from git needs it, for the green-CI check (and,
   later, the web artefact). GitHub, Settings, Developer settings, Fine-grained tokens, Generate:
   - Resource owner `Benson-Kim`, only the repository `rada-tracker`.
   - Repository permissions: **Actions: Read-only** and **Contents: Read-only** (for the web release), nothing
     else (Metadata is added by GitHub).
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
RADA_OFFICE_APP_URL=https://office.radatrack.veripay.ke
RADA_API_HOSTNAME=api.radatrack.veripay.ke
RADA_MAP_STYLE_URL=https://tiles.openfreemap.org/styles/liberty
RADA_API_CLIENT_IP_KEYS=owner-1:<owner secret>,office-1:<office secret>
RADA_SMS_WORDING_GUARDED_WRITES=false
RADA_AT_ENVIRONMENT=production
RADA_AT_USERNAME=<live username>
RADA_AT_API_KEY=<live key>
RADA_SMS_SENDER_ID=<approved sender>
RADA_GEOCODER=none
RADA_PAYMENT_SOURCES=none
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
- `RADA_PAYMENT_SOURCES=none` switches payments off (security's S-6, 2026-11-02). It trusts no callback, registers
  nothing and pulls an empty statement, which is all the worker needs. Name it alone, since the process refuses to
  start with `none` beside another source. Never `fake` in production, because the fake accepts any caller. Switch
  to `daraja` when payments go live. A release older than `none` refuses it at start-up, so set it only with a
  release that carries `rada/adapters/payments/none.py`.
- A release that carries `none.py` also refuses `fake` under `RADA_ENVIRONMENT=production`
  (`fake_payment_source_in_production`, S-6 step 3), and `deploy.sh check` stops on it before anything changes.
  An older release refuses `none` instead, so neither value works for both. Change the line to `none` in the same
  sitting as the deploy that brings `none.py`, just before `deploy.sh`, because a unit that restarts on the old
  release in between fails on `none`. If that deploy stops, or `deploy.sh rollback` returns to a release without
  `none.py`, put `fake` back first.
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

1. Check the run is green ("before the window", step 3). Then, on the repository's Releases page, open the
   prerelease `web-builds` and download both `rada-web-<sha>.tar.gz` and `rada-web-<sha>.tar.gz.sha256`.
2. On the laptop, in Git Bash, in the download folder (relative paths only; Git Bash's tar reads `C:/` as a
   remote host):
   ```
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
   - Security alerts reach a staff user only on a phone: `$R staff phone <id> --actor <super id>`, typed twice at
     the hidden prompt (`07...`, `01...` or `+254...`), never on the command line. It prints only the last three
     digits. Setting one raises a medium `staff_trust_reset`; replacing one also restarts the 72 hours. A number
     another user holds is refused (`phone_in_use`). To check without printing numbers: `runuser -u postgres --
     psql -p 5433 -d rada -Atc "select name, phone is not null from identity.users where kind = 'staff'"`.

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

## A release after the swap (every unit on the droplet)

rada-listener holds port 5027 since 2026-10-31 07:01 UTC, and `RADA_LEGACY_UNIT=fmb-listener` stays the last-resort
fall-back (the user's decision). From release-2026-10-31-3 on, deploy.sh has the checks that /opt/rada/e15.sh and
window.sh used to run. Both modes refuse a release user `rada` cannot run or read, and a config that leaves 5027
unserved. The deploy fails back when another process holds the port, and the log always ends with
`deploy.sh exit <rc>`. **window.sh and e15.sh are retired.** window.sh wants fmb-listener active, which stopped
being true at the swap. Run deploy.sh directly.

1. The tag's push run on origin and its run on benson-priori are all green, keep-guard included. Read benson-priori
   runs with `GH_TOKEN="$(gh auth token --user benson-priori)" gh run view <id> -R benson-priori/rada-tracker --json
   jobs --jq '.jobs[] | "\(.name) \(.conclusion)"'`. Never use `gh auth switch`.
2. The web release, from the laptop (it needs curl and node). The bytes go straight from GitHub to the droplet:
   ```
   GH_TOKEN="$(gh auth token --user benson-priori)" bash deploy/fetch-web-artefact.sh root@<droplet tailscale ip> \
     benson-priori/rada-tracker <sha> <tag run id>
   ```
   It stops unless both files in `web-builds` are labelled with that run, both match the digests GitHub recorded
   for them, the tarball passes its `.sha256` and the MANIFEST names `release=<sha>`. It ends by printing `RADA_WEB_ARTEFACT=/opt/rada/web-artefact/rada-web-<sha>.tar.gz`.
3. On the droplet: note main's postmaster pid (`systemctl show -p MainPID --value postgresql@16-main`). Then run
   `git -C /root/rada-src fetch -q origin && git -C /root/rada-src checkout -q <sha>`, and look at
   `git -C /root/rada-src diff --stat <current> <sha> -- apps/api/db` to see which migrations will run.
4. The dry run, which changes nothing:
   ```
   RADA_WEB_ARTEFACT=/opt/rada/web-artefact/rada-web-<sha>.tar.gz bash /root/rada-src/deploy/deploy.sh check <sha>
   ```
5. The deploy, detached, so a dropped SSH link cannot cut it off half-way:
   ```
   RADA_WEB_ARTEFACT=/opt/rada/web-artefact/rada-web-<sha>.tar.gz setsid nohup bash /root/rada-src/deploy/deploy.sh \
     <sha> > /opt/rada/deploy-<sha>.log 2>&1 < /dev/null &
   tail -f /opt/rada/deploy-<sha>.log    # until "deploy.sh exit 0"
   ```
   Don't edit `SHA=` lines in any wrapper: the sha is deploy.sh's argument.
   When origin's CI cannot run and the user chose in that session to ship on benson-priori's run, add
   `RADA_SOURCE_DIR=/root/rada-src` (checked out at `<sha>` in step 3) to the check and the deploy. deploy.sh then
   copies that tree and skips its own CI check. The copy gets modes 750/640 whatever the checkout's modes. It also
   takes any untracked file in the tree, so check `git -C /root/rada-src status --porcelain` is empty first. The
   `git -c tar.umask=0022 archive` export into `/opt/rada/src-<sha>` (used for eff7c1e to 5a142bc) carries only the
   commit's files and still works.
6. Afterwards:
   - `deploy.sh health` lists every unit ready and `port 5027: held by rada-listener; expected rada-listener`;
   - the three public health URLs answer 200;
   - `current` is the new release and `previous` the old one;
   - the tracker reconnects (`ss -tn 'sport = :5027'`) and new `telemetry.positions` rows land;
   - the listener, API and worker log `"release":"<sha>"`; the web units log only the Next.js banner, so
     `/opt/rada/current/web/MANIFEST` must say `release=<sha>`;
   - main's postmaster pid is unchanged.

   On any failure, deploy.sh has already gone back to the previous release. If a check fails after `exit 0`, run
   `deploy.sh rollback`.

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
| `curl: (22) ... 401` or `403` during the CI check | the token expired, or lacks Actions: read or Contents: read on `rada-tracker` | issue a new token ("before the window", step 4) and update `RADA_ARTEFACT_TOKEN` |
| `RADA_GEOCODER is not a known adapter; valid: ...` | the release predates adapters' `none` geocoder | deploy a commit that has it; do not switch to `fake` |
| `rada-api is not ready` | a missing secret (`RADA_OTP_PEPPER`, `RADA_TOTP_KEY`), Africa's Talking credentials, or a malformed `RADA_API_CLIENT_IP_KEYS` | the script already fell back; fix `/etc/rada/env` and deploy again |
| No `rada-web-<sha>.tar.gz` in `web-builds`, or `CI published no web build rada-web-<sha>.tar.gz` | the run is not finished, a job failed (the guard then publishes nothing), the commit has no `release-*` tag, or two newer commits' builds replaced it | wait, or fix and tag a new commit; for an older commit, re-run its tag run |
| The guard fails with `Resource not accessible by integration` on `createRelease` | `web-builds` is missing and CI may not create it on the default branch's head | create the prerelease `web-builds` once on the default branch by hand, then re-run the guard job |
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
| 2026-10-30 | release-2026-10-30-2 (d9aabeb) | | | | Pre-window, ops-and-security-5. `24d728c` gives Rada a dedicated cluster `16/rada` on 5433, so `main` (shared with other production apps) is never written or restarted. `5ad14cc` and `d9aabeb` fix two gitleaks findings: a placeholder false positive and a test kwarg. Branch run 41106024934 was all green. Tag run 41106954273 passed every check, but the web build upload hit the account's "Artifact storage quota", so no artefact exists. The user chose to free storage: b1 deleted project-manager's 13 artifacts (197 MB). Rerun the failed jobs once GitHub recounts (6 to 12 h). Droplet at 18:50 UTC, before bootstrap: 749 MB available, swap 682/2047 MB, only `16 main 5432` online (pid 3582367). `/etc/rada/env` is 0600 with profile minimal and local postgres 1. The AT username is `sandbox` and the key, artefact token and empty sender ID are as planned. `/root/rada-src` is checked out at the tag. Running bootstrap was blocked by the classifier at first; the user then added an allow rule for the droplet's ssh. The user confirmed in this session that the window may run unattended, per b1's decisions. Bootstrap, minimal profile, finished at 19:23 UTC with exit 0: `16 rada 5433` online and main unrestarted (pid 3582367); 790 MB available, swap 682 MB; DSNs on 5433; `RADA_AT_ENVIRONMENT=sandbox`. The first run stopped at the deadsnakes key: gpg's dirmngr tries IPv6, which the droplet cannot route. The key was fetched IPv4-only, and the script's fingerprint check passed. local-postgres.sh wrongly added the PGDG apt source (`grep -q` under pipefail, exit 141). Its own two files were removed and apt refreshed, so the PostgreSQL candidates are Ubuntu's again. The script fix is held until after the window. E14 at 19:31 UTC: the certificate for api.radatrack was issued, and the port-80 site is in (301). `nginx -t` refused rada-api.conf, `unknown log format "rada_json"`, because conf.d loads in name order and the format lived in rada-http.conf. The script reverted it, and the other five sites answered as before. The fix (rada-00-log.conf) waits on a push. `8b68417` moved the format to rada-00-log.conf, which sorts first; its push run was green. E14 done at 19:56 UTC: /root/rada-src at `8b68417`, `nginx-rada.sh install` and then `install web` (certificate `radatrack.veripay.ke` for radatrack and office), each file through `nginx -t` and a reload. After every reload, accounting 200, api.xcode.mgr 404, mgr.veripay 200, stg.veripay 200 and veripay.crm 200, as before. All three names answer 502 over HTTPS with HSTS until the units run. `certbot renew --dry-run --cert-name` passed per certificate; run it per cert-name, so the other apps' certificates and hooks are left alone. The tag run's failed jobs were rerun at 22:06 UTC (attempt 2). The web build passed again, but its upload hit the artefact storage quota at 22:12:37 UTC ("Artifact storage quota has been hit"), so there is still no `rada-web-d9aabeb` and E15 waits. Retries at about 23:15, 00:15, 00:55 and 01:30 UTC; the window runs tonight only if the artefact is kept by about 01:05 UTC. At 22:28 UTC the user moved the build to the benson-priori account, which has space: b1 pushed the tree and tags to private `benson-priori/rada-tracker`, and its tag run 41138084781 was all green at 22:32, keep-guard included. Web artefact provenance: repo benson-priori/rada-tracker, run 41138084781, artefact id 13018760173, head d9aabeb, 89062061 bytes, digest sha256:0f3f0de4a21a894b0bf5ffc5160a5aaa34fc4ab550f62f70f7b38e668c14c058. The droplet downloaded it directly at 22:33 UTC, with no token or URL printed or in argv, into /opt/rada/web-artefact (root 0700). The zip's sha256 matched the digest, the tarball passed `sha256sum -c`, and its MANIFEST reads release=d9aabeb, node=v24.22.1. E15 and the window run with `RADA_WEB_ARTEFACT` set inline, never in /etc/rada/env. The source still comes from Benson-Kim via the deploy key, with require_green_ci on push run 41106024934. E15 started at 22:33:42 UTC and FAILED at 22:34:16 UTC with exit 1. The release installed, but `radactl ops env-check` died on import: `rada/adapters/http.py` imports httpx, which was only in the dev extra, so requirements.lock had neither httpx nor httpcore. CI never saw it because it installs dev. The host was unchanged: no current, no units, no migration. The d9aabeb release dir stays in /opt/rada/releases (never current) and can be removed after the window. Fix `6e87864` (b1's go at 22:41 UTC): httpx moved into dependencies, and the lock regenerated with uv 0.13.6 and CI's command. CI's lock check gives an empty diff, and only httpx 0.28.1 and httpcore 1.0.9 are added. test_runtime_dependencies.py asserts every third-party import under rada/ is in the lock; it was red on httpx before the fix and is green after. Pushed to feat/frontend and tagged `release-2026-10-30-3`. CI on -3 was red at `test`, 1 failed of 3425: tests/security/test_supply_chain.py asserted `"http" not in dep` for every runtime dependency, which catches httpx. `079fed1` (b1's go at 22:45 UTC) matches direct references instead (`@`, `://`, or a VCS `+` prefix), which also rejects `name @ file:///…`. It is tagged `release-2026-10-30-4`; -3 stays where it is. Lesson: after a dependency change, run every test that reads pyproject or the lock (test_ops_cli.py, test_supply_chain.py, test_runtime_dependencies.py), not just the new one. test_ops_cli's lock test needs uv on PATH. The -4 artefact (benson-priori run 41140224774, artefact id 13018793096, 89064609 bytes, digest sha256:cbbd71a2cad0894f066e56cb9b2176aeb37396fbed8540010ee82dea7474472b) was fetched and verified on the droplet at 22:51 UTC. The digest matched, `sha256sum -c` passed, and the MANIFEST reads release=079fed1, node=v24.22.1. Benson-Kim branch run 41140170520 on 079fed1 was green. E15 on 079fed1 passed at 22:52:42 UTC (EXIT=0, 957 MB available), but `db lint` reported "0 sql files checked": settings.db_dir resolves to `.venv/lib/python3.13/db` in a non-editable install, and nothing set RADA_DB_DIR. So migrate would have applied nothing, and the harness stubs radactl, so CI could not see it. Fix `c0e6fe0` (b1's go at 22:58 UTC, deploy.sh only, no new release): `db_radactl` runs every radactl db call with RADA_DB_DIR=<release>/apps/api/db. `require_db_tree` refuses a release whose db/migrations holds no .sql, before any radactl call. Covered by harness scenario 21 and two tests in test_deploy_sh.py. The release stays 079fed1; /root/rada-src goes to c0e6fe0. The release tree holds 41 migrations, 398 repeatables and 1 grants.sql: 440 files. E15 with rada-src at c0e6fe0 passed at 23:07:41 UTC: "440 sql files checked", 943 MB available. The memory gate started at 23:08:00 UTC. Guard: the five RADA_DB_*_DSN on 5433; Sentry and drill empty. Baseline: 977 MB available, swap 755 MB used, main pid 3582367, the 5 sites as before. (a) created the roles and the rada database on 16/rada and applied all 41 migrations; core.schema_migrations has 41 rows. (c): rada-api ready at 23:08:16 (909 MB available after, 56M); rada-worker ready at 23:08:23 (850 MB, 41M). GATE FAILED at 23:09:29 (exit 4): rada-web-owner looped on `status=200/CHDIR`, "Permission denied". The release's web/ was `drwx------ root:rada`. pack-web.sh's mktemp staging dir (0700) is the tarball's root entry, and root's tar restored that mode onto web/. (d) restored the host at 23:09:30: units inactive, no current or previous, fmb-listener active on 5027, 914 MB available, main pid unchanged, the 5 sites unchanged. Web memory is still unmeasured. Fix `a2f6885` (b1's go at 23:13 UTC, deploy.sh and the harness): `chmod -R u=rwX,g=rX` on web/ after the unpack. The harness now runs the real chmod and checks modes (web/ 750; a packed 0700 dir and 0600 file come out 750 and 640). Next: rada-src goes to a2f6885, the 079fed1 release dir is removed so E15 re-installs it, then E15 with a read check as rada (`runuser -u rada -- find … ! -readable`), then the gate again. E15 with rada-src at a2f6885 passed at 23:20:54 UTC: the release was re-installed, 440 sql files checked, web/ is 750 root:rada, the read check as rada found nothing unreadable, and `.venv/bin/python` is executable by rada. The first read-check attempt's only output was find's own cwd, /root, which rada cannot enter; the check now starts from /. The memory gate run 2, 23:21:04 to 23:26:48 UTC, PASSED (exit 0). Baseline: main pid 3582367, swap 749 MB used. Ledger: 41 = 41. Ready: api 23:21:17, worker 23:21:25, web-owner 23:21:32, web-office 23:21:40. Available memory: 900, 844, 794 and 743 MB after each start. The 10 samples read 743, 742, 735, 734, 704, 704, 716, 716, 715 and 721 MB, so the minimum was 704 MB against a 150 MB floor. Swap: si at most 6, so 0 throughout. Peak MemoryCurrent: api 56M, worker 42M, web-owner 56M, web-office 56M, about 210M in all. No trims needed. At the end: all four ready, sites unchanged with Rada running, no OOM. (d): no current or previous, fmb-listener active on 5027, 941 MB available, sites unchanged. Finding: both web units end `failed` after a stop. Next's standalone server exits 143 on SIGTERM; `SuccessExitStatus=143` is a follow-up. |
| 2026-10-31 | release-2026-10-30-4 (079fed1), apps only | 21 s (23:35:26 to 23:35:47 UTC) | | | ops-and-security-5, at b1's go (23:35 UTC): API, worker and both web apps only. The 5027 swap waits, because devices.session_started rejects any IMEI not in devices.devices, and 16/rada had 0 devices. /etc/rada/env was backed up to env.before-apps-only, then RADA_UNITS lost rada-listener and RADA_LEGACY_UNIT was emptied; no other key changed. RADA_TIMERS and RADA_CANARY_IMEI are empty. A first start at 23:32 UTC ran nothing: a trailing `&` backgrounded the whole `cat > window.sh && … &&` chain, so cat read /dev/null and the script was empty. Copy first, then start detached, in two commands. `RADA_WEB_ARTEFACT=… deploy.sh 079fed1…` with rada-src at a2f6885: env-check ok, lint 440, migrate a no-op; api, worker, web-owner and web-office ready; exit 0. fmb-listener stayed active and enabled on 5027 (python3 pid 3582268) before and after. Verified: `deploy.sh health` all four ready, current 079fed1, previous none. From outside over HTTPS, both web /api/health/ready and api /healthz answer 200; api /readyz is 404 by design (rada-api.conf:33). The 5 sites unchanged, main pid 3582367 unchanged, 690 MB available, no OOM; api 59M, worker 41M, web-owner 49M, web-office 45M. No `staff create`: the user runs create, password and totp in the morning. /root/live-imeis.txt (root 0600) holds the 1 IMEI seen in the last 24 h, for onboarding. The listener swap comes later, once the live IMEIs are enrolled: restore both keys from the backup and run the same deploy. No rollback rehearsal tonight; `deploy.sh rollback` has no previous and no legacy configured. |
| 2026-10-31 | release-2026-10-31 (e82373b), apps only | 22 s (06:45:44 to 06:46:06 UTC) | | | ops-and-security-7, approved by the user in that session. The owner sign-in fix. Benson-Kim branch run 41176305336 and benson-priori tag run 41177032018 were all green. Artefact 13032874246 (89064655 bytes, digest sha256:27afff5b…9b42) was fetched by the droplet and verified (digest, `sha256sum -c`, MANIFEST release=e82373b, node=v24.22.1). rada-src was at e82373b. E15 EXIT=0: web/ 750 root:rada, the read and run checks as rada ok, 671 MB available. No `db/` change since 079fed1, so the migrate was a no-op. window.sh EXIT=0, and the four units were ready in 15 s. fmb-listener was unchanged on 5027 (pid 3582268), and main's pid stayed 3582367. After: the 3 public health URLs answered 200, current e82373b, previous 079fed1, 716 MB available. |
| 2026-10-31 | release-2026-10-31 (e82373b), LISTENER SWAP | 25 s (07:01:18 to 07:01:43 UTC) | | | ops-and-security-7, approved by the user in that session ("Yes, run the swap now"). The first run, at 06:59:54, REFUSED safely before any change. Its guard spliced `KEYS`, which starts with `^`, into `"^[<>] $KEYS"`, so the key-line pattern never matched and every rewrite looked like it touched other keys. swap.sh lines 47 and 48 now use `${KEYS#^}`. The old copy is kept as swap.sh.before-keys-fix; the new sha256 starts f0bb7bb7. A scratch rewrite proved the fix first: exactly the 4 RADA_UNITS and RADA_LEGACY_UNIT lines differ, and 0 others. Second run: `--check` ok, 1 of 1 live IMEI enrolled; env diff of only the two keys; env-check ok; migrate a no-op; fmb-listener stopped; rada-listener ready at 07:01:27, then api, worker and both web apps; deploy.sh exit 0, SWAP DONE. After: rada-listener (radactl pid 1252958) owns 5027, and fmb-listener is inactive and disabled. The tracker reconnected at 07:01:58 (codec 8E; 11 + 1 records ACKed). By 07:02:43, 21 rows were in telemetry.positions, none quarantined and none without a tenant. The 3 health URLs answered 200, main's pid stayed 3582367, and 726 MB was available (swap 813/2047 MB). RADA_TIMERS is still empty, so backups wait for the user's four items. The old dashboard's records.jsonl no longer grows. Rollback to the old listener: `cp -p /etc/rada/env.before-swap /etc/rada/env`, then the same deploy (the swap's own failure path). |
| 2026-10-31 | release-2026-10-31-2 (c06a4f6), page look, all units | 42 s (07:40:26 to 07:41:08 UTC) | | | ops-and-security-7, approved by the user in that session ("Yes, when the tag is green"). Committed and tagged by fmb-listener-b3. Origin push run 41180301021 and benson-priori tag run 41180818442 were all green, keep-guard included. Artefact 13034677837 (89083353 bytes, digest sha256:3145dd35…4b15) was verified on the droplet (digest, `sha256sum -c`, MANIFEST release=c06a4f6). rada-src at c06a4f6; `SHA=` updated in e15.sh, window.sh and swap.sh. E15 EXIT=0 (read and run checks ok, 721 MB available); release.env holds RADA_RELEASE=c06a4f6; no `db/` change. window.sh was NOT used: its guards want fmb-listener active and RADA_LEGACY_UNIT empty, the pre-swap state. Instead `RADA_WEB_ARTEFACT=… deploy.sh c06a4f6…` ran directly, log /opt/rada/deploy-c06a4f6.log. Each unit passed deploy.sh's readiness check (fail_back to previous was armed), exit 0. After: 3 health URLs 200; current c06a4f6, previous e82373b; rada-listener (pid 1274487) on 5027, fmb-listener inactive and disabled. The tracker reconnected at 07:40:41 (first ACK 07:40:42); 13 telemetry.positions rows by 07:41:29. Listener, API and worker log `"release":"c06a4f6…"` (42 lines; the 11 `dev` lines are from the old processes before they stopped). main pid 3582367; 787 MB available, swap 872/2047 MB. |
| 2026-10-31 | release-2026-10-31-3 (6abd16a), deploy.sh guards, all units | 27 s (09:04:51 to 09:05:18 UTC) | | | ops-and-security-9, approved by the user in that session ("Commit and push in 1 commit, tag the release and deploy"). The first release by the new "A release after the swap" steps: window.sh and e15.sh retired, deploy.sh run directly. Origin push run 41186045493 (deploy-scripts: harness scenarios 22 to 27 and the as-root web checks passed) and PR run 41186048733 (secrets green with the `.gitleaksignore` fingerprints) were all green, as was benson-priori tag run 41186500344, keep-guard included. `deploy/fetch-web-artefact.sh` fetched artefact 13037365515 (89091499 bytes, digest sha256:6f9bb5e1…b4d2) and verified it on the droplet (digest, `sha256sum -c`, MANIFEST release=6abd16a). rada-src at 6abd16a; no `db/` change since c06a4f6. `deploy.sh check` passed (env ok, 440 sql files linted). `deploy.sh 6abd16a…` exit 0, log /opt/rada/deploy-6abd16a….log. After: `deploy.sh health` shows "port 5027: held by rada-listener; expected rada-listener", fmb-listener inactive and disabled; 3 health URLs 200; current 6abd16a, previous c06a4f6; rada-listener (pid 1320118) on 5027. The tracker was accepted at 09:05:05; 33 telemetry.positions rows by 09:06:10. Listener, API and worker log `"release":"6abd16a…"` (48 lines); the web units log only the Next.js banner, so their MANIFEST is the release check (now in step 6). main pid 3582367, rada pid 876337, both unchanged; 767 MB available, swap 878/2047 MB. |
| 2026-10-31 | release-2026-10-31-4 (eff7c1e), legacy import, auto zones, history replay, all units | 25 s (14:22:08 to 14:22:33 UTC) | | | ops-and-security-9, approved by the user in this session ("Yes, option 1. Commit everything that is there to be committed, even from other sessions"). Origin CI could not run: every job of push runs 41207684370 and 41207683910 and PR run 41207688762 was refused unstarted, "recent account payments have failed or your spending limit needs to be increased" (Benson-Kim billing). deploy.sh's require_green_ci reads Benson-Kim, so the user chose in this session "Ship on benson-priori's run": benson-priori tag run 41208825227 was all green, keep-guard included (branch run 41208825361 failed only at the PR-opening job, as before). fetch-web-artefact.sh verified artefact 13045751828 (89095553 bytes, digest sha256:6380eb4a…73ed). The first `deploy.sh check` with RADA_SOURCE_DIR=/root/rada-src refused safely ("user rada cannot run …/.venv/bin/python"): copy_source's tar keeps /root/rada-src's 0700 dir modes. That unused release dir was removed, the commit exported with `git -c tar.umask=0022 archive` into /opt/rada/src-<sha> (755/644, 1477 files), and the check passed from there (env ok, 450 sql files). `RADA_SOURCE_DIR=/opt/rada/src-<sha> RADA_WEB_ARTEFACT=… deploy.sh <sha>` applied 0045_legacy_import and 0046_auto_zones; every unit ready; exit 0. After: `deploy.sh health` all ready, "port 5027: held by rada-listener", fmb-listener inactive and disabled; 3 health URLs 200; current eff7c1e, previous 6abd16a; MANIFEST release=eff7c1e; 43 listener/API/worker log lines carry the release; 21 telemetry.positions rows by 14:23:25. main pid 3582367 and rada pid 876337 unchanged; 664 MB available. Follow-up: copy_source should normalise modes as web/ does, so RADA_SOURCE_DIR works from /root/rada-src. |
| 2026-10-31 | release-2026-10-31-5 (f6dabb1), on-screen owner sign-in code, password-only staff sign-in, sign-out fix, all units | 27 s (19:42:28 to 19:42:55 UTC) | | | The on-screen code session, approved by the user in that session ("Yes, ship all of it", then "Ship on benson-priori's run"). One commit carrying ops-and-security-9's 0047 and sign-out fix. Origin push runs 41234629206 and 41234637001 and PR run 41234633620 were refused unstarted (Benson-Kim billing). Benson-priori tag run 41234674404 was all green, keep-guard included. fetch-web-artefact.sh verified artefact 13054684962 (89099045 bytes, digest sha256:77f32af8…2896). The commit was exported with `git -c tar.umask=0022 archive` into /opt/rada/src-<sha> (755/644, 1481 files). `deploy.sh check` passed (env ok, 453 sql files). `RADA_SOURCE_DIR=/opt/rada/src-<sha> RADA_WEB_ARTEFACT=… deploy.sh <sha>` applied 0047_staff_password_only; every unit ready; exit 0. After: `deploy.sh health` all ready, "port 5027: held by rada-listener", fmb-listener inactive and disabled; radatrack and office /api/health/ready and api /healthz 200; current f6dabb1, previous eff7c1e; MANIFEST release=f6dabb1; 35 listener/API/worker log lines carry the release; 37 telemetry.positions rows in 3 minutes. main pid 3582367 and rada pid 876337 unchanged. RADA_OTP_ON_SCREEN_PHONES stays unset until the user types it into /etc/rada/env and restarts rada-api. |
| 2026-11-01 | release-2026-11-01 (5a142bc), on-screen sign-in code decoder fix, all units | 21 s (16:38:19 to 16:38:40 UTC) | | | The on-screen code session, approved by the user in that session ("Yes, ship it now"). The user reported the code never showed. Since 21:00 UTC on 31 Oct the API had returned it for the listed phone (`otp_send on_screen` logged, the SMS refused as blacklisted), but web-owner answered 502 `invalid_response` each time: `OtpSentSchema` checked the code against a regex missing its backslash, six letter d's, so every real code failed the decoder. The fix reuses `VerificationCode`, and a contract test decodes a reply with and without a code. Origin push runs 41326425887 and 41326421814 and PR run 41326428379 were green, as was benson-priori tag run 41326431323, keep-guard included. fetch-web-artefact.sh verified artefact 13091807028 (89100342 bytes, digest sha256:703d9ff6…8484). The source was exported with `git -c tar.umask=0022 archive` into /opt/rada/src-<sha> (1481 files); no `db/` change. `deploy.sh check` passed (env ok, 453 sql files), then `deploy.sh <sha>` exit 0. After: `deploy.sh health` all ready, "port 5027: held by rada-listener", fmb-listener inactive and disabled; the 3 health URLs 200; current 5a142bc, previous f6dabb1; MANIFEST release=5a142bc; 35 listener/API/worker log lines carry the release; the tracker ACKs records under the new release. The broken pattern is in 4 files of the previous owner bundle and 0 of the current, which has the fixed one in 4. main pid 3582367 and rada pid 876337 unchanged; 624 MB available. |
| 2026-11-03 | release-2026-11-03 (f532ffa), learned routes per zone pair, trips judged against their checkpoints, the checkpoint map, all units | 33 s (19:04:43 to 19:05:16 UTC) | | | ops-and-security-6, approved by the user in that session ("Commit and push now, deploy after a /compact", then "Switch to none, then deploy" and "Delete both, then deploy"). Origin push run 41696265089 and PR run 41696275001 were green on f532ffa, as were the tag runs on origin (41697656796) and benson-priori (41697717666), keep-guard included. fetch-web-artefact.sh verified artefact 13262906302 (89120363 bytes, digest sha256:0322a62e…4962). rada-src at f532ffa, clean. `/etc/rada/env` was backed up to env.before-2026-11-03: the release refuses `RADA_PAYMENT_SOURCES=fake` in production, so it now reads `none`. The first `deploy.sh check` failed, changing nothing, because env-check refuses keys Rada no longer reads; the two empty `RADA_DARAJA_STATUS_RESULT_URL` and `_TIMEOUT_URL` lines were deleted. The env differs from the backup in those 3 lines only. The second check passed (env ok, 482 sql files). `deploy.sh <sha>` applied migrations 0048 to 0061, every unit was ready, exit 0, log /opt/rada/deploy-f532ffa.log. After: `deploy.sh health` all ready, "port 5027: held by rada-listener", fmb-listener inactive and disabled; the 3 health URLs 200; current f532ffa, previous 5a142bc; MANIFEST release=f532ffa; the tracker is connected, with 15 telemetry.positions rows from 19:05:00 to about 19:06; 47 listener/API/worker log lines carry the release; the worker logged 0 `state_invalid` and 0 errors. main pid 3582367 and rada pid 876337 unchanged; 576 MB available, swap 873/2047 MB. |
| 2026-11-03 | (no release) shared team accounts, one per role | | | | ops-and-security-6, the lead's item: the user decided "One shared login per app" in trips-engineer-5's session, then here "so an account per role" and "Office: Ops, Owner site: Member". The classifier blocked this session from making the accounts, as a permission grant, so the user ran every step in their own droplet terminal and typed each password at the hidden prompt. Office: support `b9827585-82fa-44ab-9a07-21ac57810c41` and ops `1e29eb52-d75d-4f6a-90af-8ad43f7aa7b9`, by `radactl staff create`, `staff password`, then `identity.staff_password_only_set` over the admin connection; both active, password set, password_only true. Owner site, tenant `5fa72203-…`: viewer `ec511f57-1edf-4ce1-9e67-2d5da4ae9f95` and member `93b279f2-16c4-4e7b-8d2c-3bf0ae19f174`, all vehicles, by `tenancy.invite_create` then `invite_accept` as postgres (the procs send no SMS). AT refuses the team numbers as blacklisted, so their codes come only through `RADA_OTP_ON_SCREEN_PHONES`: backups env.before-team-viewer (the list before tonight) and env.before-team-member, the list now 4 entries, env-check ok, rada-api restarted at 19:36:42 and 19:52:34 UTC, NRestarts 0, `deploy.sh health` exit 0. The first health run, 1 s after a restart, failed only because rada-api takes about 3 s to listen on 9102; a recheck was fine and nothing was rolled back. At 19:53 UTC the list still held the viewer's earlier number, so the user swapped that one entry (backup env.before-team-viewer-2, the one line changed, keys unchanged) and restarted rada-api at 19:57:44 UTC. After: all 4 entries belong to a user, viewer and member both on the list, NRestarts 0, `deploy.sh health` exit 0, the 3 health URLs 200. Accepted by the user: on the owner site the number alone signs anyone in, and every owner role holds `phone_change`. Undo: remove the viewer and member on the owner site's Team page; restore env.before-team-viewer and restart rada-api; `radactl staff disable <id> --actor <a super's id>` for each office account. |
| 2026-11-05 | release-2026-11-05 (653cb6e), noise runs and engine 3 behind its per-tenant switch (off), the owner and office visibility screens, a searchable paged vehicle list, all units | 25 s (18:48:54 to 18:49:19 UTC) | | | The learning session, approved by the user in that session ("if we have better learning, we commit, push and deploy"). Migrations: 0062_learning_noise.sql. Artefact from the copy's tag run 42084809337, every job green. After: all units ready, port 5027 held by rada-listener, both web health URLs 200, the tracker reconnected and positions kept landing, each cluster's postmaster pid unchanged. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`; migrations are not rolled back, and the SQL undo is engine 3 staying off. `radactl trips compare` crashed in this release on a config built from `__dataclass_fields__`; the fix is in the next release. |
| 2026-11-06 | release-2026-11-06 (85ff359), numbered pages and search for every list, the zone replay before publishing, the OpenStreetMap credit, all units | 42 s (08:42:47 to 08:43:29 UTC) | | | The learning session, approved by the user in that session ("deploy it with the fixes, inlcuding paging"). No migrations: procs and grants only (41 files under `db/` since 653cb6e). Origin push run 42187447258 and the copy's tag run 42188479261 were all green, keep-guard included. Artefact 13489715125 (89129310 bytes, digest sha256:cebdc963…49a7) was verified on the droplet. `deploy.sh check` passed (env ok, 507 sql files clean), then the deploy, log /opt/rada/deploy-85ff359.log, exit 0. After: all units ready, port 5027 held by rada-listener, fmb-listener inactive and disabled; both web health URLs 200 and the API's local /readyz 200 (the API has no public site); current 85ff359, previous 653cb6e; the tracker reconnected and 112 positions landed by 08:44:42; listener, API and worker log `"release":"85ff359…"`; MANIFEST release=85ff359; main pid 3582367 unchanged; 690 MB available. `RADA_GEOCODER` stays `none`. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`, back to 653cb6e. The Trackers screen now lists in IMEI order, not most recently heard first. |
| 2026-11-06 | release-2026-11-06b (df6a187), zones keep their centre across rebuilds, unnamed night spots are "Night parking N", all units; then automatic zones version 4 published and tenant 5fa72203-… moved to engine 3 | 42 s (09:30:42 to 09:31:24 UTC) | | | The learning session, approved by the user in that session ("fix the errors, publish and switch on"). No migrations: one proc changed (`fleet.zone_set_auto_publish`). The copy's tag run 42194224468 was green on every job, keep-guard included. Artefact 13491951597 (89137754 bytes, digest sha256:9561f9ad…bf9a) was verified on the droplet. `deploy.sh check` passed (env ok, 507 sql files), then the deploy, log /opt/rada/deploy-df6a187.log, exit 0. After: `deploy.sh health` exit 0, port 5027 held by rada-listener, the API's /readyz and both web health URLs 200, current df6a187, previous 85ff359, MANIFEST release=df6a187, positions landing, main pid 3582367 unchanged. Then `radactl trips compare --days 28 --new-zones` with a one-off `RADA_GEOCODER=nominatim` (log /root/compare-2026-11-06b.log): engine 2 on the new zones 227 -> 227 trips, none lost; engine 3 243 of 244, the one fewer a 2.9 km holding loop on Tue 3 Nov. `radactl zones auto --yes` with the same one-off env published version 4 at 09:34:41 UTC (12 zones, 9 termini). `radactl trips engine --version 3 --yes`, actor the user's super, at 09:35:12 UTC, audited old 2, new 3. `/etc/rada/env` still reads `RADA_GEOCODER=none`. Undo: `radactl trips engine --version 2 --yes` for the tenant; the zones go back by publishing version 3's zones from the owner's screen; the code by `deploy.sh rollback` to 85ff359. |
| 2026-11-06 | (no release) place lookup switched on: `RADA_GEOCODER=nominatim`, `RADA_NOMINATIM_URL=https://nominatim.openstreetmap.org` | | | | The learning session, approved by the user in that session ("On now, guard next release", "No preview"). Backup /etc/rada/env.before-geocoder-2026-11-06; the env differs from it in those 2 lines only (the URL line was the unused default `http://127.0.0.1:8080`); `radactl ops env-check` ok. Only rada-worker reads the setting: restarted at 10:37:06 UTC, NRestarts 0. The first `deploy.sh health`, 1 s after the restart, failed only because the worker was not yet listening on 9103; a recheck at 10:37:21 was exit 0, and the 3 health URLs 200. What uses it now: `radactl zones auto` and `trips compare` without a one-off override. The worker's place learner names turn-back and long-stop ends only, which engines 2 and 3 never close with, so it makes no lookups for any tenant today; the guard that keeps a long stop starting 20:00 to 05:00 from the lookup is in the next release. Undo: restore the backup and restart rada-worker. |
| 2026-11-06 | release-2026-11-06c (27a6273), night spots keep their "Night parking N" across zone rebuilds, a long stop that starts 20:00 to 05:00 is never sent to the place lookup, all units | 33 s (11:50:52 to 11:51:25 UTC) | | | The learning session, approved by the user in that session ("continue, when done commit and deploy"). No migrations: one proc changed, `fleet.auto_zones_list` (gains a `name` column; its old signature is dropped at the head of its definition, grant unchanged). Origin push run 42210675917, origin tag run 42210724848 and the copy's tag run 42210744992 were all green, keep-guard included. Artefact 13498976660 (89127106 bytes, digest sha256:5f93cfaa…ceab9) was verified on the droplet. `deploy.sh check` passed (env ok, 507 sql files), then the deploy, log /opt/rada/deploy-27a6273.log, exit 0. After: `deploy.sh health` exit 0, every unit ready, port 5027 held by rada-listener, fmb-listener inactive and disabled; both web health URLs and the API's local /readyz 200; current 27a6273, previous df6a187; MANIFEST release=27a6273; listener, API and worker log the release; 23 positions in the 2 minutes after; the worker logged no error; `fleet.auto_zones_list` returns `name` and rada_worker can still run it; main pid 3582367 unchanged; 699 MB available. `RADA_GEOCODER` stays `nominatim`. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`, back to df6a187; the extra column is harmless to that release. |
| 2026-11-13 | release-2026-11-13b (b4b6992), usual trip per route and time of day, trip engine settings screen, all units | 41 s (14:54:17 to 14:54:58 UTC) | | | ops-and-security-13, approved by the user in that session ("Yes, all changes you have and need to be committed, yes. leave only what is explicitly not to be committed. then push, tag, watch ci, merge and deploy"). release-2026-11-13 (74e9aca) was red at frontend lint (origin tag run 43424632192, keep-guard with it) and was never deployed; its tag stays. b4b6992 is the lead's lint fix: eslint --fix and Prettier on 9 frontend files, and one hours check written without a non-null assertion (same result). The tag runs on origin (43438985796) and benson-priori (43439010209) were all green, keep-guard included; main was fast-forwarded from 97ee518 to b4b6992 on both. Tailscale SSH asked for a check, which the user approved. fetch-web-artefact.sh verified artefact 14044967982 (89127252 bytes, digest sha256:3f18f16e…991f). rada-src at b4b6992, clean; the `db/` diff from 27a6273 is 13 files. `deploy.sh check` passed (env ok, 509 sql files); it logs "egress helper /usr/local/sbin/rada-egress missing; firewall state unchanged". `deploy.sh <sha>` applied 0063_route_norms (trips.route_norm_trips, route_norms_apply, route_norms_for and attest_sim; engine_thresholds gains norm_band_hours and norm_min_trips), every unit was ready, exit 0, log /opt/rada/deploy-b4b6992….log. After: `deploy.sh health` all ready, "port 5027: held by rada-listener", fmb-listener inactive and disabled; the 3 health URLs 200; current b4b6992, previous 27a6273; MANIFEST release=b4b6992; latest schema migration 63; the tracker reconnected, with 29 telemetry.positions rows from 14:54:40 to 14:56:20; 48 listener/API/worker log lines carry the release; the worker logged 0 errors and 0 `state_invalid`. main pid 3582367 and rada pid 876337 unchanged; 592 MB available, swap 848/2047 MB. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`. |
| 2026-11-14 | release-2026-11-14b (00fafb0), trip engine 3 accepted by the database again, the trip-engine-behind alert, opentelemetry-api 1.45.2, all units | 38 s (18:21:34 to 18:22:12 UTC) | | | The engine-3 trips fix, sessions 1 to 3, as the user asked ("Deploy, switch back to engine 3, and run back-fill"). Since 2026-11-06 13:49 UTC the database refused every engine-3 batch (`trips.trip_reasons` and the 0053 checks knew versions 1 and 2 only), so KDU 573T's engine cursor froze; its positions were all kept. release-2026-11-14 (9d7522c, the fix) was red only at supply-chain: pip-audit found CVE-2026-126360 in opentelemetry-api 1.45.1, a new advisory; keep-guard deleted the artefact, and that tag was never deployed. 00fafb0 pins 1.45.2 (one lock entry). Its tag runs on origin (43609924881) and benson-priori (43609928908) were all green, keep-guard included. Tailscale SSH asked for a check, which the user approved. fetch-web-artefact.sh verified artefact 14120505582 (89129502 bytes, digest sha256:c0fd3876…f4a7). rada-src at 00fafb0, clean; the `db/` diff from b4b6992 is 10 files. `deploy.sh check` passed (env ok, 511 sql files). `deploy.sh <sha>` applied 0064_trips_engine_v3 (the three trip checks take version 3 with version 2's rules; `trips.engine_states.behind_alerted_at`), every unit was ready, exit 0, log /opt/rada/deploy-00fafb0….log. After: `deploy.sh health` exit 0, "port 5027: held by rada-listener"; the 3 health URLs 200; current 00fafb0, previous b4b6992; MANIFEST release=00fafb0; latest schema migration 64; 36 listener/API/worker log lines carry the release; main pid 3500753 and rada pid 3500757 unchanged; 529 MB available. The engine stays on version 3; its cursor moved from 2026-11-06 13:49:10 to 16:51:58 within a minute of the deploy and keeps catching up. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`; 0064 is not rolled back and is harmless to b4b6992. |
| 2026-11-14 | release-2026-11-14c (3ec392c), the late-record re-run uses the tenant's trip engine, all units | 34 s (20:23:47 to 20:24:21 UTC) | | | The re-run fix, re-run sessions 3 to 6, approved by the user in session 5 ("Yes, release it") and confirmed in session 6 ("Yes, deploy and rebuild"). `trips.rerun_late_records` always rebuilt days with engine 2 (compose.py `tuned(...)`), so at 18:24 and 18:29 UTC it rewrote three engine-3 trips of KDU 573T (Nairobi 7 Nov 00:22, 8 Nov 07:32 and 09:26) as engine 2. 3ec392c makes `trips.rerun_work_list` return each day's tenant and re-runs that day under the tenant's own engine. Its tag runs on origin (43634148404) and benson-priori (43634157871) were all green, keep-guard included. fetch-web-artefact.sh verified artefact 14129467732 (89123408 bytes, digest sha256:4ae674f9…b9e5). rada-src at 3ec392c, clean; the `db/` diff from 00fafb0 is CONTRACT.md and procs/trips/070_rerun.sql, no migration. `deploy.sh check` passed (env ok, 511 sql files). `deploy.sh <sha>` applied procs/trips/070_rerun.sql, every unit was ready, exit 0, log /opt/rada/deploy-3ec392c….log. After: `deploy.sh health` exit 0, "port 5027: held by rada-listener"; the 3 health URLs 200; current 3ec392c, previous 00fafb0; MANIFEST release=3ec392c; latest schema migration 64; 39 listener/API/worker log lines carry the release; 73 positions in the first 5 minutes; main pid 3500753 and rada pid 3500757 unchanged. The three trips were rebuilt by two day-bounded `trips.rerun_queue` rows (6 Nov from 00:22:32.5+03, 8 Nov from 07:32:29.5+03), the re-run itself then queued 7 Nov from the same start; the three days were rebuilt 20:27 to 20:29 UTC, 0 trips gone, and all 73 KDU 573T trips since the switch are engine 3. No back-fill, so the five 6 Nov morning trips made before the engine switch stay engine 2. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`. |
| 2026-11-14 | release-2026-11-14d (e90ac1f), the owner trip dialog shows each place once, says why a trip is Partial and shows the usual trip for the departure's time of day; route learning puts checkpoints only on roads 80% of runs share, all units | 35 s (22:51:43 to 22:52:18 UTC) | | | trips-dialog-2, approved by the user in that session ("If all work is done yes, ship it"). Item 5, renames, was not done: the user gave no names. Its tag runs on origin (43649387008) and benson-priori (43649391257) were all green, keep-guard included. fetch-web-artefact.sh verified artefact 14135109078 (89127538 bytes, digest sha256:d1d7d0f9…c793). rada-src at e90ac1f, clean; no `db/` change since 3ec392c. `deploy.sh check` passed (env ok, 511 sql files). `deploy.sh <sha>` migrated nothing new, every unit was ready, exit 0, log /opt/rada/deploy-e90ac1f.log. After: `deploy.sh health` exit 0, "port 5027: held by rada-listener"; the 3 health URLs 200; current e90ac1f, previous 3ec392c; MANIFEST release=e90ac1f; latest schema migration 64; 43 listener/API/worker log lines carry the release; the tracker reconnected and 20 positions landed in 10 minutes; the worker logged 0 errors and 0 `trips.engine_failed`; main pid 3500753 and rada pid 3500757 unchanged; 585 MB available. The owner bundle holds "Why partial" and "Other times of day", which the previous one lacks. The new route learning first runs at the nightly `trips.learn_routes` (00:20 UTC); a route it changes re-runs the tenant's last 28 days. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`. |
| 2026-11-25 | release-2026-11-25 (48199c7), API contracts, the technician app, phone approval and push, all units | 46 s (06:57:35 to 06:58:21 UTC) | | | The CI-release session, approved by the user in that session ("Yes, ship both", then "Yes, ship now, let store work come after it"). Origin's CI cannot run (billing), so it shipped on benson-priori's tag run 45562521690, green at attempt 3. Attempts 1 and 2 failed only at the guard's `createRelease`, with 403: GitHub refuses CI's token a new release on a commit that changes a workflow file unless a branch points at it. To ship that day, benson-priori's develop was fast-forwarded to 48199c7 (its run 45564147015 cancelled) and the tag `web-48199c7…` made by hand (its push run 45563777162 was green); the lasting fix is the `web-builds` prerelease. fetch-web-artefact.sh verified the build (89613425 bytes, digest sha256:f3c60e25…b1dc). Deployed with `RADA_SOURCE_DIR=/root/rada-src` at 48199c7. Migrations 0065 to 0067 applied (latest 67); `identity.push_tokens` exists. After: `deploy.sh health` exit 0, "port 5027: held by rada-listener"; the public URLs 200; current 48199c7, previous e90ac1f; main pid 3500753 unchanged; the listener, API and worker logs carry the release. The user ran `nginx-rada.sh install api` at 07:08:47 UTC: rada-api.conf (photo uploads up to 6 MB), rada-00-log.conf (webhook paths cut in the access log) and rada-http.conf now match the release, and `nginx -t` passes. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`. |
| 2026-11-28 | release-2026-11-28 (dd59ec1), several roles on one account, vehicle reassignment between fleets, staff-scoped vehicle lists, four bounded reads, all units | 48 s (18:19:53 to 18:20:41 UTC) | | | This session, at the user's go ("let's deploy the changes", then "Add the log row"). **benson-priori/rada-tracker is public from 2026-11-28**, so CI runs again: both accounts had been refusing every job unstarted ("recent account payments have failed or your spending limit needs to be increased") — Benson-Kim since 2026-11-24, benson-priori from 19:47 UTC on 2026-11-27. Benson-Kim stays private and blocked, and its `main` is 8 commits behind; nothing depends on it now. PR #5 was merged into main (dd59ec1) and tagged. Both the main push run 46174210786 and the tag run 46174229788 were all green, keep-guard included, and `secrets` was gitleaks over the full history at `fetch-depth: 0` — worth having on the commit that made the repo public. **Run-id trap:** two runs raced on the one sha and the main push run published first, so the `web-builds` assets are labelled `run 46174210786`, not the tag run; `fetch-web-artefact.sh` refuses an id that does not match the label, so read the label rather than assume the tag's. `/root/rada-src` was repointed with `git remote set-url origin https://github.com/benson-priori/rada-tracker.git` and fetched the sha directly: no git bundle, no `RADA_ARTEFACT_TOKEN`, both of which the public repo retires. Dump first, 70 MB in 31 s, to `/root/rada-pre-release-2026-11-28-20261128T181722Z.dump`; `pg_dump` cannot write into `/root` as the postgres user, so root's shell owns the redirect. Artefact 89724862 bytes, `sha256:e37068f4…100c`, verified on the droplet. `deploy.sh check` passed (env ok, 573 sql files, 0 out of order). rada-worker was stopped first, per the 2026-11-25 `policies/trips.sql` deadlock, and the switch restarted it. 78 files under `apps/api/db` migrated across identity, tenancy, fleet, telemetry and trips; exit 0. After: `deploy.sh health` all five ready, "port 5027: held by rada-listener; expected rada-listener", fmb-listener inactive and disabled; current dd59ec1, previous cf7076d; MANIFEST release=dd59ec1; the 3 public health URLs 200; 78 listener/API/worker log lines carry the release; 117 `telemetry.positions` rows in the first minutes and 39,579 over 24 h, `core.events_parked` 0; main's postmaster pid 2561547 unchanged; 540 MB available, units 43–99 MB, no OOM. **Pre-existing failure, not from this release:** all 20 `alerts.notifications` of the last 24 h failed and none sent, newest 10:05 UTC, well before the deploy — 15 sms `blacklisted` (Africa's Talking refuses those recipients; an opt-in does not clear it and there is still no paid sender ID) and 5 push `push_disabled`. `alerts.delivery_reports` is empty for the period. Owners are getting no alerts on any channel. `deploy.sh` still warns `egress helper /usr/local/sbin/rada-egress missing; firewall state unchanged`, as on earlier releases. No rollback rehearsal. Undo: `bash /opt/rada/current/deploy/deploy.sh rollback`. |
