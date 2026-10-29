# Host hardening trial (a scratch droplet only)

Proves on a real host what the repository tests can only read: security's review findings H1, M2, M4 and L1
(`requests-to-ops.md`, the 2026-10-23 security entry). Until this trial passes, the full bootstrap profile
refuses a host that runs Tailscale, and `rebuild-droplet.md` keeps using `minimal`.

**Never run this on the shared droplet.** The full profile replaces its resolver, firewall and SSH settings and
schedules nightly reboots, which would hit the other application on it. Use a new droplet and destroy it after.

What changed, and what the trial proves:
- **H1.** The ruleset replaces only `table inet rada`, admits tailscaled's own packets by their bypass mark and
  UDP 41641 inbound, and loads through `rada-firewall apply`. That arms a 3-minute revert, which only
  `rada-firewall confirm` from a new tailnet session disarms.
- **M2.** Caddy's admin API is a socket in `/run/caddy`, mode 0750, owned by the caddy user. Nothing listens
  on port 2019.
- **M4.**
  - NTP leaves only from the time daemon's user.
  - Echo requests leave only from root.
  - dnsmasq answers only the allowlisted names, and gives NXDOMAIN for every other name. The deploy names
    resolve only between `rada-egress open` and `close`.
- **L1.** Caddy's header block says `defer`. `caddy validate` in bootstrap covers it.
- **Also fixed:** the resolver config loaded the deploy list permanently. That kept GitHub and PyPI reachable
  outside the deploy window, and on a fresh host dnsmasq failed to start before the list was installed.

Time: about 30 minutes. Cost: a few cents of droplet time.

## Steps

1. **Create the droplet.** In DigitalOcean, create Ubuntu 24.04, the smallest size, in the same region, with
   your SSH key. Log in with the Droplet Console (DigitalOcean's web console; it needs no password).
2. **Tailscale.**
   ```
   curl -fsSL https://tailscale.com/install.sh | sh
   tailscale up --ssh
   tailscale ip -4
   ```
   From the laptop, `ssh root@<that 100.x address>` must work before you go on. Use that session from here.
3. **Copy `deploy/` only**, from the laptop in the repository root:
   ```
   tar czf - deploy | ssh root@<100.x> 'mkdir -p /root/rada-src && tar xzf - -C /root/rada-src'
   ```
4. **A trial env file** on the droplet. Every value is a placeholder, and nothing in it is a secret:
   ```
   install -d -m 0755 /etc/rada
   printf '%s\n' RADA_BOOTSTRAP_PROFILE=full RADA_ENVIRONMENT=test-drive RADA_API_HOSTNAME=trial.invalid \
     RADA_DB_OWNER_DSN=postgresql://trial:trial@db.invalid:25060/rada > /etc/rada/env
   chmod 0600 /etc/rada/env
   ```
5. **Bootstrap, with the trial flag on the command line** (never in the env file; `radactl ops env-check` would
   flag it there):
   ```
   RADA_TAILSCALE_FIREWALL_TRIAL=1 bash /root/rada-src/deploy/bootstrap-droplet.sh
   ```
   It ends with "Loaded /etc/nftables.conf. It is deleted again in 180 seconds unless you confirm."
6. **Confirm from a new session**, within 3 minutes, in a second laptop terminal:
   ```
   ssh root@<100.x> rada-firewall confirm
   ```
   - Expected: `confirmed: the revert is disarmed ...`.
   - If it refuses with `client unknown`, Tailscale SSH did not pass the client's address. Note the output of
     `ssh root@<100.x> 'echo $SSH_CONNECTION; echo $SSH_CLIENT'` for the report, and let the rules revert.
   - If the new session cannot get in, **this is the H1 failure the trial looks for.** Do nothing: after 3
     minutes the table is deleted and access returns. Write down what failed and go to step 9.
7. **Checks.** Run each on the droplet, over the tailnet. Each line says what to expect.
   ```
   reboot
   ```
   After a minute or two, `ssh root@<100.x>` works again. Then:
   ```
   nft list table inet rada | head -3              # the table loaded at boot (confirmed)
   tailscale netcheck | head -5                    # UDP: true
   timedatectl timesync-status | head -4           # a server and a recent poll
   ping -c1 -W2 1.1.1.1                            # root: 1 received
   sudo -u rada ping -c1 -W2 1.1.1.1               # fails: 100% loss or not permitted
   dig +short api.safaricom.co.ke @127.0.0.1       # addresses
   nft list set inet rada egress_core | grep -c elements   # 1: dnsmasq added them
   dig nothing-here-$RANDOM.example.com @127.0.0.1 | grep status   # NXDOMAIN
   dig github.com @127.0.0.1 | grep status         # NXDOMAIN outside the deploy window
   rada-egress open; dig +short github.com @127.0.0.1; rada-egress close   # addresses only while open
   dig github.com @127.0.0.1 | grep status         # NXDOMAIN again
   curl -sS -m5 -o /dev/null -w '%{http_code}\n' https://api.safaricom.co.ke   # an HTTP code
   curl -sS -m5 https://example.com                # Could not resolve host
   ss -ltn | grep -c ':2019 '                      # 0: no admin port
   ls -ld /run/caddy                               # drwxr-x--- caddy caddy
   sudo -u rada curl -s --unix-socket /run/caddy/admin.sock http://localhost/config/ ; echo $?   # 7: refused
   curl -s --unix-socket /run/caddy/admin.sock http://localhost/config/ | head -c 60; echo   # root: JSON
   systemctl reload caddy && systemctl is-active caddy   # active
   ```
8. **The revert works.** Run `rada-firewall apply` and do not confirm. After 3 minutes, `nft list table inet
   rada` says the table does not exist. Then run `rada-firewall apply` and confirm from a new session.
9. **Destroy the droplet**, and remove it from the tailnet in the Tailscale admin console.
10. **Report** on the board, as `user -> ops: host-hardening trial passed`, or `failed at step N` with the
    output of that step (none of it is secret). Ops then lifts bootstrap's refusal and updates
    `rebuild-droplet.md` step 5.
