# Client country for detection (GeoIP)

Requested by the security track (`docs/handoffs/requests-to-ops.md`, item 2): detection rule D3 (new country
login) needs a country per request.

## Decision

Caddy stays the stock binary from the Cloudsmith apt repository; no custom build with a GeoIP module. The
country is resolved in the API from a MaxMind GeoLite2-Country database on disk:

- `bootstrap-droplet.sh` installs `geoipupdate` when `MAXMIND_ACCOUNT_ID` and `MAXMIND_LICENSE_KEY` are set
  in `/etc/rada/env`, writes `/etc/GeoIP.conf` (edition `GeoLite2-Country`, directory `/var/lib/GeoIP`) and
  runs the first update; the package's timer refreshes it weekly. `updates.maxmind.com` is in the egress
  allowlist (ADR-0023).
- The API reads `/var/lib/GeoIP/GeoLite2-Country.mmdb` with the pure-Python `maxminddb` reader (security
  track's dependency to add when D3 is implemented), looks up the client IP taken from `X-Real-IP` (which
  only Caddy sets, see below) and sets the request's country; `ZZ` when the database is missing or the
  address is private. D3 runs only when a country is known.
- Caddy strips any client-supplied `X-Rada-Country`, `X-Forwarded-For` and `Forwarded` and overwrites
  `X-Real-IP` and `X-Forwarded-For` with the connecting address (`deploy/Caddyfile`), so the API never sees
  a spoofed origin.

## Why not a Caddy GeoIP module

A custom Caddy build means a binary outside apt (no unattended security updates, one more thing to pin and
rebuild in pre-mortem 2), for a header the API can compute itself from a file we already control.

## Operational notes

- The free GeoLite2 licence requires a MaxMind account; the account id and key are secrets in the env file
  and the break-glass kit.
- Country accuracy for Kenyan mobile carriers is good at country level; nothing finer is used.
- Dependency ledger entry: `docs/ops/dependencies.md` (MaxMind licence).
