# ADR-0021: Prometheus client metrics on loopback, scraped by Grafana Alloy into Grafana Cloud

## Status
Accepted (2026-10-16, track B)

## Context

Plan 6.8 names the numbers the developer must see before a customer does: connections, packets per
second, parse errors, ACK latency, command timeouts, position lag per vehicle, worker backlog,
inbox-to-matched latency, SMS sent, failed and cost, auth failures, 403, 404 and 429 counts, RLS denials,
outbox backlog. The hand-off asks for a Prometheus registry exposed on a loopback-only port per process and
a Grafana Cloud free-tier agent. The listener already keeps a `Counter` named `stats`; its behaviour must
not change.

The-fool pre-mortem on this decision: (a) a metric with an IMEI or phone label explodes cardinality and
leaks PII to a third party; (b) Grafana Agent reached end of life in November 2025, so a config written
for it is dead on arrival; (c) a scrape endpoint reachable from the internet is a free reconnaissance
feed; (d) "no data" is the hardest alert to get right on a free tier.

## Decision

1. `prometheus_client` with one `CollectorRegistry` per process, built by `rada.ops.metrics.Metrics(process,
   release)`. Metric families are defined once in that class with the names in `docs/ops/metrics.md`,
   prefix `rada_`, units in the name (`_seconds`, `_cents`, `_total`).
2. The listener is instrumented without changing it: `ListenerCollector(listener)` reads `stats`,
   `active`, `sessions` and `per_ip` at scrape time and maps each `stats` key to a named counter
   (unknown keys appear as `rada_listener_stat_total{key=...}` so nothing is lost, but alert only on a named
   counter: a key under the catch-all exists only after its first event, so `increase()` misses the first
   ones). ACK latency and packet count
   need one hook, `hooks.on_packet(imei, records, seconds)`, requested from the app session.
3. Each process serves `/metrics`, `/healthz` and `/readyz` from `rada.ops.health.OpsServer`, a 100-line
   asyncio HTTP server that refuses to bind to anything but loopback. Ports: listener 9101, api 9102,
   worker 9103, set by the systemd units. Caddy answers 404 for `/metrics` and `/readyz` on the public
   hostname.
4. Grafana Alloy (apt.grafana.com, key pinned) scrapes the three ports and the host (`node_exporter`
   collectors for cpu, disk, filesystem, memory, network, systemd units) every 30 s and remote-writes to
   Grafana Cloud free tier. Credentials live in `/etc/default/alloy`. Alloy replaces the Grafana Agent the
   hand-off named because the Agent is end of life.
5. Label policy: no IMEI, phone, user or token labels ever. `plate` is allowed on `rada_positions_lag_seconds`
   (bounded by the fleet size, under 1000 for the MVP). `shortcode` and `consumer` are bounded by
   configuration. `route` is the FastAPI route template, never the raw path.
6. Dead-man's switches are healthchecks.io checks pinged by the processes and jobs, not Grafana "no data"
   rules: the listener heartbeat, the canary and every scheduled job ping; a missed ping pages.
7. Dashboards are JSON under `docs/ops/dashboards/` and imported into Grafana Cloud; alert rules and their
   routing are in `docs/ops/alerts.md`.

## Consequences

### Positive
- One scrape config, one registry class, one place to add a metric; the free tier (10k series) is ample.
- The listener's hot path gains two integer increments and one histogram observation per packet.
- Scrape endpoints are unreachable from outside by construction (bind check plus nftables plus Caddy).

### Negative
- `prometheus_client` is a new runtime dependency (pure Python, no transitive dependencies).
- Grafana Cloud is a third party that sees metric names and plates; plates are vehicle identifiers, not
  personal data, and the alternative (self-hosted Prometheus) is one more service for one person.
- Per-process registries mean the API's counters reset on restart; `rate()` and `increase()` handle it.

### Neutral
- Alloy's configuration language differs from the Agent's YAML; `deploy/alloy.config` is 50 lines.

## Alternatives considered

- **OpenTelemetry metrics SDK and OTLP**: heavier dependency tree and a collector to run; nothing in the
  requirements needs traces yet; deferred.
- **StatsD or push gateway**: push models hide a dead process; rejected.
- **Grafana Agent static mode** (as named in the hand-off): end of life; rejected in favour of Alloy.
- **Self-hosted Prometheus and Grafana on the droplet**: more disk, more units, more to rebuild in
  pre-mortem 2; rejected for the MVP.

## References
- `docs/ops/metrics.md`, `docs/ops/alerts.md`, `docs/ops/monitors.md`, `deploy/alloy.config`.
- Plan 6.8 and ADR-010; hand-off backlog item 2; `docs/ops/README.md` pre-mortem 1 failure 1.
