# Metrics

Decision: ADR-0021. Implementation: `rada.ops.metrics`. Scrape: Grafana Alloy (`deploy/alloy.config`) on
loopback ports 9101 (listener), 9102 (api), 9103 (worker), every 30 s, into Grafana Cloud.

## Names

All names start with `rada_`; units are in the name; counters end in `_total`.

| Metric | Type | Labels | Process | Source |
|---|---|---|---|---|
| `rada_build_info` | gauge (1) | `process`, `release`, `python` | all | `Metrics()` |
| `rada_db_errors_total` | counter | `sqlstate` | all | `Db._run` (app session, optional) |
| `rada_db_pool_connections` | gauge | `state` = `open`, `idle` | all | `DbPoolCollector` |
| `rada_db_pool_max` | gauge | | all | `DbPoolCollector` |
| `rada_job_runs_total` | counter | `job`, `result` = `ok`, `fail` | worker, ops | `health.job()` / `Metrics.time_job()` |
| `rada_job_seconds` | histogram | `job` | worker, ops | same |
| `rada_listener_connections_active` | gauge | | listener | `ListenerCollector` (`Listener.active`) |
| `rada_listener_sessions` | gauge | | listener | `ListenerCollector` (`len(sessions)`) |
| `rada_listener_peers` | gauge | | listener | `ListenerCollector` (`len(per_ip)`) |
| `rada_listener_records_total` | counter | | listener | `stats["records"]` |
| `rada_listener_duplicate_records_total` | counter | | listener | `stats["duplicates"]` |
| `rada_listener_rejected_records_total` | counter | | listener | `stats["rejected_records"]` |
| `rada_listener_rejected_imei_total` | counter | | listener | `stats["rejected_imei"]` |
| `rada_listener_duplicate_sessions_total` | counter | | listener | `stats["duplicate_session"]` |
| `rada_listener_refused_connections_total` | counter | | listener | `stats["refused_limit"]` |
| `rada_listener_parse_errors_total` | counter | | listener | `stats["dropped_bad_packet"]` |
| `rada_listener_internal_errors_total` | counter | | listener | `stats["dropped_error"]` |
| `rada_listener_command_timeouts_total` | counter | | listener | `stats["command_timeout"]` |
| `rada_listener_records_out_of_order_total` | counter | | listener | `stats["records_out_of_order"]` |
| `rada_listener_stat_total` | counter | `key` | listener | any `stats` key without a row above |
| `rada_listener_packets_total` | counter | | listener | `hooks.on_packet` |
| `rada_listener_ack_seconds` | histogram | | listener | `hooks.on_packet` (frame complete to ACK write) |
| `rada_outbox_backlog_events` | gauge | `consumer` | worker | `core.events_backlog()` |
| `rada_outbox_oldest_pending_seconds` | gauge | `consumer` | worker | same |
| `rada_outbox_parked_events` | gauge | `consumer` | worker | same (`parked`: set aside, waiting for an operator) |
| `rada_worker_events_total` | counter | `type`, `result` | worker | event loop |
| `rada_job_last_success_timestamp_seconds` | gauge | `job` | worker | `WorkerMetrics.job_ran` (absent until the job's first success after a start) |
| `rada_job_interval_seconds` | gauge | `job` | worker | `WorkerMetrics`: the job's schedule (86400 for a daily one), read by alerts 38 and 39 |
| `rada_worker_loop_alive` | gauge | `loop` | worker | `Supervisor`: 1 while a loop's or job's task runs and is on time |
| `rada_worker_loop_failures_total` | counter | `loop` | worker | `Loop`: steps that raised |
| `rada_worker_items_total` | counter | `loop`, `outcome` | worker | `Loop`: items a step finished, by outcome. `loop="security_notice"` counts each security alert it told of as `sent`, `unreached` or `quiet`, from 0 at start. `loop="rerun"` (`rebuilt`, `skipped`, `failed`, `timeout`) counts each vehicle-day `trips.rerun_late_records` tried, and `loop="route_learning"` (`published`, `unchanged`, `stale`, `failed`, `timeout`) each tenant `trips.learn_routes` learned, every series from 0 at start; a call cut off by the job's own timeout counts none of its items (only `rada_job_runs_total{result="fail"}` moves). Alerts 52 and 53 read `timeout` |
| `rada_worker_outbox_parked_total` | counter | `consumer` | worker | the outbox consumer, on each park |
| `rada_payments_invariant_ok` | gauge | `name` | worker | `payments.job_invariants`: 1 holds, 0 fails |
| `rada_billing_invariant_failing` | gauge | `check` | worker | `billing.job_invariants` (billing spec 6.4): the rows failing each check, 0 while it holds. The check names are a fixed constant in the worker, so the label is bounded; a name outside it is logged and not exported. Read by alerts 46 to 49 |
| `rada_telemetry_partition_months_ahead` | gauge | `relation` | worker | `telemetry.job_ensure_partitions` |
| `rada_telemetry_default_partition_rows` | gauge | `relation` | worker | same |
| `rada_positions_lag_seconds` | gauge | `vehicle_id` | worker | now minus newest position per vehicle |
| `rada_payment_inbox_to_matched_seconds` | histogram | | worker | matcher |
| `rada_payment_feed_lag_seconds` | gauge | `shortcode` | worker | feed health |
| `rada_sms_total` | counter | `gateway`, `result` | worker | SMS adapter cost decorator |
| `rada_sms_cost_cents_total` | counter | `gateway` | worker | same |
| `rada_http_requests_total` | counter | `method`, `route`, `status` | api | middleware (security track) |
| `rada_http_request_seconds` | histogram | `method`, `route` | api | same |
| `rada_auth_failures_total` | counter | `kind` | api | identity |
| `rada_http_denied_total` | counter | `status` = `403`, `404`, `429` | api | middleware |
| `rada_rls_denials_total` | counter | | api, worker | `Db` error mapping for `RD403`/`RD404` from procedures |

Host metrics come from Alloy's `prometheus.exporter.unix` (`node_*`), including `node_systemd_unit_state`
for `rada-*`, `caddy`, `dnsmasq`, `nftables` and `alloy`.

## Rules

- Never a label that can hold an IMEI, phone number, user id, token or free text. `vehicle_id`, the vehicle's
  UUID, is the only per-vehicle label and appears only on `rada_positions_lag_seconds`. It is deliberately not
  the plate: a plate identifies a vehicle to anyone who reads the series, and Grafana Cloud is a third party,
  while a UUID means nothing outside our own database. Resolve it to a plate when looking at the alert, not in
  the metric.
- `route` is the FastAPI route template (`/vehicles/{id}`), never the concrete path.
- New metric: add it to `Metrics.__init__`, to this table, and to a dashboard or an alert. A metric nobody
  looks at is deleted.
- Histogram buckets are fixed per family (`ACK_BUCKETS`, `HTTP_BUCKETS`, `LAG_BUCKETS`, `JOB_BUCKETS`);
  changing them changes every quantile query, so do it in an ADR amendment.

## Wiring

```python
metrics = Metrics("listener", release=obs.release)
listener = Listener(store, limits, host, port, hooks=metrics.listener_hooks())
metrics.registry.register(ListenerCollector(listener))
metrics.registry.register(DbPoolCollector(db))
await OpsServer(Health("listener", db=db), metrics, host=s.ops_host, port=s.ops_port).start()
```

Locally: `curl -s 127.0.0.1:9101/metrics | grep rada_listener` once the listener runs with
`RADA_OPS_PORT=9101`.

If the metrics stop (alert 41), check the pipe, not the processes; the heartbeats (alerts 1 and 8) and
UptimeRobot still watch those. Run `systemctl status alloy`, then `journalctl -u alloy -n 50` for remote-write
errors (a rotated Grafana token in `/etc/default/alloy`, egress to Grafana Cloud refused by nftables), then
`curl -s 127.0.0.1:9101/metrics | head` to confirm the processes still serve.

## Tests

`tests/ops/test_metrics.py`: every `stats` key renders under its named family and unknown keys under
`rada_listener_stat_total{key=...}`; hooks observe the histogram and packet counter; `time_job` records
`ok` and `fail`; registries are independent; `/metrics` is served by `OpsServer` with the Prometheus
content type.
