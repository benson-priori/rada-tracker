# ADR-0023: Default-deny egress with nftables sets filled by the local resolver

## Status
Accepted (2026-10-16, track B)

## Context

Plan ADR-011 and the red team (plan 9.3 vectors 4 and 5) require an egress allowlist on the droplet:
Safaricom, the SMS gateway, Sentry, Grafana, healthchecks, the managed Postgres host, apt mirrors, and
GitHub and PyPI only during a deploy. The adversary model includes a compromised dependency or process
trying to call home or exfiltrate. Most of those endpoints sit behind CDNs whose addresses change daily,
and the managed Postgres host is a name, not an address.

The-fool pre-mortem on this decision: (a) static IP lists rot and the first silent breakage is the
payment callback or the database (pre-mortem 1 failure 1); (b) if the firewall comes up after the
resolver, or the resolver after the processes, the first boot after a kernel update ends in a restart
loop; (c) a "deploy only" set that any process can fill by resolving `pypi.org` is not deploy-only; (d)
DNS itself is an exfiltration channel if processes may talk to any resolver; (e) Docker rewrites the
firewall under you.

## Decision

1. **nftables** (`deploy/nftables.conf`): input policy drop except loopback, established, ICMP, SSH
   (rate limited), 80 and 443 (Caddy) and 5027 (trackers); forward policy drop; output policy drop except
   loopback, established, NTP, ICMP, DNS from the `dnsmasq` user to the two configured upstream
   resolvers, and TCP 80, 443 and the Postgres port to addresses in the `egress_core` sets, plus TCP 22
   and 443 to addresses in the `egress_deploy` sets. Drops are logged at 2 per second.
2. **dnsmasq** is the only resolver (`systemd-resolved` stub off, `/etc/resolv.conf` points at
   127.0.0.1). `/etc/dnsmasq.d/rada.conf` lists every name a process may reach with an `nftset=` directive,
   so the addresses in each DNS answer are added to the matching set before the answer is returned. A name
   not in the list resolves but remains unreachable. The list is rendered by `bootstrap-droplet.sh` from
   `/etc/rada/env` (database host, Sentry host, Grafana host, healthchecks host, Spaces endpoint) plus the
   fixed names (Safaricom, Africa's Talking, apt mirrors, pinned third-party repositories, ACME and OCSP,
   MaxMind).
3. **Deploy-only egress**: GitHub, PyPI and the Geofabrik download are in a separate dnsmasq file that
   is loaded only by `rada-egress open` and unloaded by `rada-egress close`, which also flushes the deploy
   sets; the sets additionally expire elements after 3 h. `deploy.sh` opens before the clone and closes
   right after the hashed `pip install`, with a trap so a failed deploy still closes.
4. **Ordering**: `dnsmasq.service` requires and starts after `nftables.service`; every `rada-*` unit
   starts after both. The rebuild drill reboots the droplet and checks that the listener reaches the
   database on first boot (pre-mortem 1 failure 1).
5. **Docker** (Nominatim only, optional): `iptables: false`, host networking, so the ruleset above is the
   only firewall and the container's listener is protected by the input policy.
6. Changes to the allowlist are changes to `deploy/dnsmasq-rada.conf.tmpl` reviewed in the repository
   and applied by re-running the bootstrap; nothing is edited by hand on the box.

## Consequences

### Positive
- The allowlist is by name, so CDN churn does not break payments or the database.
- Only dnsmasq may speak to the outside on port 53; DNS tunnelling from a compromised process is blocked.
- A compromised process cannot reach PyPI or GitHub outside a deploy window, and the window is logged.
- One file to review for every outbound destination of the whole product.

### Negative
- Every new provider requires a line in the template and a bootstrap re-run; forgetting it fails closed
  (visible in `journalctl -k | grep rada-out-drop`).
- Set elements for the core sets are not expired, so a long-lived host accumulates stale CDN addresses;
  harmless for security (they were legitimate answers) and reset by the bootstrap.
- A process that connects to a literal IP it did not resolve through dnsmasq is blocked; nothing in Rada
  does that, and it would be a finding if it did.

### Neutral
- The DigitalOcean cloud firewall remains in front for inbound rules; outbound control lives on the host
  because the cloud firewall cannot allow by name.

## Alternatives considered

- **Static CIDR lists**: rot; rejected (pre-mortem a).
- **DigitalOcean cloud firewall outbound rules**: IP-based, same rot, no deploy window; rejected for
  outbound, kept for inbound defence in depth.
- **An egress proxy (squid) with a domain allowlist**: proper for HTTP, but Postgres and SMTP-like
  protocols do not proxy, and it is one more service to rebuild; rejected.
- **Periodic resolution script refreshing the sets**: races between refresh and address change; the
  resolver-driven approach has no race because the set is updated before the client receives the answer.

## References
- `deploy/nftables.conf`, `deploy/dnsmasq-rada.conf.tmpl`, `deploy/dnsmasq-rada-deploy.conf`,
  `deploy/rada-egress`, `deploy/bootstrap-droplet.sh`, `docs/runbooks/rebuild-droplet.md`.
- Plan ADR-011 and 9.3; hand-off backlog item 4; `docs/ops/README.md` pre-mortem 1 failure 1 and 2 failure 5.
