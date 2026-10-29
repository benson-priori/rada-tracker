# Rada

Vehicle tracking and M-Pesa revenue assurance for matatu owners, on Teltonika FMB trackers.

## Layout

```
apps/
  api/                  backend (Python 3.13, FastAPI, asyncpg, stored procedures only)
    pyproject.toml      the only Python project; run pytest and radactl from here
    rada/               the package: core, devices, identity, adapters, api, ops, security, ...
    db/                 migrations, procs, policies, grants, pgTAP tests, CONTRACT.md
    tests/
  frontend/             client monorepo (web and mobile hosts, shared packages)
    apps/               web/owner, web/office, mobile/owner, mobile/technicians
    features/           one feature per backend module (table below)
    packages/           api-client, access, context, design-tokens, observability, sync, ui-web, ui-native
  legacy-fmb-listener/  the original single-file listener, reference only
deploy/                 systemd units, Caddyfile, deploy.sh, env template
docs/                   plan, ADRs, hand-offs (docs/handoffs/BOARD.md is the team board), runbooks, security
.github/workflows/      CI (tests on Postgres, pgTAP, gitleaks, pip-audit, SBOM)
```

## Backend module to frontend feature

The frontend mirrors the backend: each `apps/api/rada/<module>` with user-facing behaviour has exactly one `apps/frontend/features/<module>` that consumes its routes through `packages/api-client`. Same name on both sides, so a change on one side names the folder on the other.

| Backend module (`apps/api/rada/`) | Frontend feature (`apps/frontend/features/`) | What it covers |
|---|---|---|
| `identity` | `identity` | OTP, PIN, sessions, step-up, staff login |
| `tenancy` | `tenancy` | tenants, members, invites, support grants, ownership transfer; Office "customers" |
| `devices` | `devices` | inventory, rejected connections, commands, profiles |
| `install` | `install` | install requests, jobs, live checks, technicians (Fundi) |
| `fleet` | `fleet` | vehicles, payment targets, zones, learned places |
| `telemetry` | `telemetry` | live positions, device events |
| `trips` | `trips` | trips, timeline, expected takings |
| `payments` | `payments` | M-Pesa inbox, matching, unmatched queue, cash handed in, hesabu |
| `alerts` | `alerts` | alert feed and notification preferences |
| `billing` | `billing` | packages, subscriptions, invoices |
| `reports` | `reports` | today, week, drill-down, CSV export |
| `audit` | `audit` | activity feed (owner) and audit log (Office) |
| `core`, `ops`, `adapters`, `api/security` | no feature; served by `packages/` | shared plumbing |

## Working on the backend

```
pip install -e "apps/api[dev]"
cd apps/api
radactl db lint
radactl db test
ruff check --fix . && ruff format . && lint-imports && pytest -q
```

Local Postgres runs on port 54329 from `.local/pgdata`; start it from your own terminal (see `docs/handoffs/tracks-adapters-ops-security.md` section 3).
