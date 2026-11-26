# Dependency ledger

Pre-mortem 1 failure 2: the SMS balance ran out while the developer was unreachable and nobody else could top
it up. Every external thing that can expire, run out of credit or be cancelled is listed here with its renewal
date, who can act, and how. Reviewed on the first of the month; alert 29 in `docs/ops/alerts.md` covers the
prepaid balances that expose an API.

Fill the blanks as each account is created; a row with an empty owner is a single point of failure.

| Dependency | Kind | Renews or runs out | Who can act | How | Alert |
|---|---|---|---|---|---|
| Africa's Talking SMS | prepaid credit | on use | developer, second person | dashboard top-up with the shared payment method | balance gauge, alert 29 |
| Safaricom Daraja app | credentials and C2B URL registration | no expiry, but the app can be disabled | developer only (Safaricom portal) | re-register through the portal; days, not hours | none possible |
| DigitalOcean account | card charge, monthly | monthly | developer, second person (recovery code in the break-glass kit) | card on file; second card in the kit | DigitalOcean email |
| DigitalOcean managed database | monthly, included above | monthly | same | same | disk alert 17 |
| Managed database admin role | confirm at provisioning, not an expiry | developer | run `select rolname, rolsuper, rolbypassrls from pg_roles where rolname = current_user` as the deploy role and record the answer here and in `docs/runbooks/restore.md`. It decides whether a restore can validate foreign keys on force-RLS tables, and whether the database session restores two dropped constraints (migration 0010, ADR-0025). Answer today: unknown, no cluster exists yet | none |
| Activity visibility for the admin role | confirm at provisioning, not an expiry | developer | as `RADA_DB_ADMIN_DSN`, `select count(*) from pg_stat_activity where usename <> current_user and query <> '<insufficient privilege>'` is above 0 while another role is connected; else grant `pg_read_all_stats` (`docs/runbooks/worker-backlog.md` section D) | none, a blind query reports no long writer |
| Restore drill cluster | monthly, a second cluster or a throwaway droplet | developer | provision PostgreSQL 16 with an admin role that has CREATEDB and BYPASSRLS (or is superuser), a `rada_owner` role and egress from the droplet; set `RADA_DRILL_ADMIN_DSN` (`docs/runbooks/restore.md` section B) | the drill logs `restore drill on the live cluster` |
| DigitalOcean Spaces (backups) | monthly, included above | monthly | same | same | alert 20 |
| Domain `priori.co.ke` | registration | yearly | developer | registrar renewal | registrar email, alert 28 |
| Domain `veripay.ke` (`radatrack`, `office.radatrack`, `api.radatrack`) | registration; `api.radatrack` is an A record to 164.90.218.101, `radatrack` and `office.radatrack` point at MochaHost | yearly | the user | registrar renewal | registrar email, alert 28 |
| TLS certificate, `api.radatrack` | Let's Encrypt, 90 days | automatic | nobody needed | the shared droplet's certbot timer renews it (webroot, then an nginx reload); failure shows as alert 28 | alert 28 |
| TLS certificates, `radatrack` and `office.radatrack` | cPanel AutoSSL, 90 days | automatic while their DNS points at MochaHost | the user, second person (cPanel login in the kit) | cPanel, SSL/TLS Status, Run AutoSSL | alert 28 |
| MochaHost cPanel hosting (both web apps) | hosting plan | on the plan's term (record the date here) | the user, second person (cPanel login in the kit) | MochaHost client area renewal | MochaHost email; the two web health monitors in `monitors.md` |
| MochaHost Node.js runtime | Node 20.x under Setup Node.js App, at least 20.9 (Next 16's floor) | Node 20 reached end of life on 2026-04-30 and gets no security fixes | developer | when cPanel offers Node 22 or 24, move both apps (set the version, restart, rerun the cutover's health checks) and the CI smoke's pinned `node-version` with them | none; check the cPanel version list at the monthly review |
| GitHub Actions storage | artefact quota of the plan | on use; artefacts expire after 14 days | developer | delete old artefacts, or wait for them to expire, before a release tag | the release's upload step fails, so no web release exists to deploy |
| GitHub artefact token (`RADA_ARTEFACT_TOKEN`) | fine-grained, Actions: read and Contents: read (the `web-builds` prerelease) on `rada-tracker` | on its expiry date (set to 90 days; record it here) | developer | new token, then `/etc/rada/env` and the kit | the next deploy stops at the fetch with 401 |
| GitHub deploy key `rada_deploy` | read-only, for the droplet's clone | no expiry; revoke on host or person change | developer | repository Settings, Deploy keys | the next deploy's clone fails |
| Sentry | free tier quota, monthly | monthly | developer | reduce sample rate or upgrade | Sentry quota email |
| Grafana Cloud | free tier quota, monthly | monthly | developer | drop a metric or upgrade | Grafana email |
| healthchecks.io | free tier, 20 checks | on adding checks | developer | prune or upgrade | the table in `monitors.md` |
| UptimeRobot | free tier, 50 monitors | none | developer | none expected | none |
| MaxMind GeoLite2 | licence key | yearly | developer | regenerate the key, update `/etc/rada/env` | `geoipupdate` failure in the journal |
| Tailscale | free tier | none | developer, second person | invite the second person to the tailnet | none |
| GitHub | free plan | none | developer | none expected | none |
| Trackers' SIM data bundles | prepaid per SIM | monthly | developer, second person | bulk top-up with the carrier | silence alert 9 |
| Break-glass kit | sealed credential set | on every secret change | developer writes, second person holds | `docs/runbooks/break-glass.md` | manual review, monthly |

## Monthly review (first of the month, 10 minutes)

1. Any row whose date has passed or whose owner is empty.
2. Prepaid balances: SMS credit, SIM bundles, DigitalOcean balance.
3. Free-tier usage: Sentry events, Grafana series, healthchecks count.
4. Is the break-glass kit newer than the last change to `/etc/rada/env`?
5. Record the review date here.

Reviews: (none yet)
