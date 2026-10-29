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
| TLS certificates | Let's Encrypt, 90 days | automatic | nobody needed | Caddy renews; failure shows as alert 28 | alert 28 |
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
