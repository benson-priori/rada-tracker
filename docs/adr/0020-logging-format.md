# ADR-0020: Structured JSON logs to stdout, Sentry for errors, PII hashed before it leaves the box

## Status
Accepted (2026-10-16, track B)

## Context

Three processes (listener, api, worker) run as systemd units on one droplet and write to journald. One
developer reads the logs, mostly after the fact, often from a phone. Pre-mortem 1 in `docs/ops/README.md`
(developer unreachable) needs a second person to be able to answer "what happened at 02:10" from the
journal alone, and pre-mortem failure 1.4 needs a deploy to be traceable to a release. The product handles
phone numbers and tracker IMEIs; Sentry is a third party, journald is our own disk.

The-fool pre-mortem on this decision raised two failure modes: (a) PII scrubbing that works only on the
message string and misses `extra` fields and breadcrumbs, and (b) a format that nobody can grep from a phone
at 03:00. Both shaped the decision below.

## Decision

1. Every process calls `rada.ops.observability.configure(process_name)` as its first statement. It installs
   one root handler writing one JSON object per line to stdout (journald keeps it), level from
   `RADA_LOG_LEVEL`, format `json` in production and `text` locally (`RADA_LOG_FORMAT`).
2. Fixed fields on every line: `ts` (UTC, millisecond, `Z`), `level`, `logger`, `msg`, `process`, `release`,
   `pid`; `exc` when an exception is attached. Context fields (`imei`, `tenant_id`, `request_id`, `peer`,
   `job`, ...) come from `bind(**fields)` (a contextvar, task-local under asyncio) or from `extra=`; both
   are flattened into the same object. Base fields win over context on a name clash.
3. The release is resolved once: `RADA_RELEASE`, then the `RELEASE` file `deploy.sh` writes next to
   `pyproject.toml`, then `git rev-parse` on a developer machine, else `dev`.
4. Sentry is initialised only when `RADA_SENTRY_DSN` (or the plain `SENTRY_DSN` the hand-off named) is set,
   with `send_default_pii=False`, the release and environment above, `LoggingIntegration` (breadcrumbs at
   INFO, events at ERROR), and `before_send` and `before_breadcrumb` that walk the whole event (message,
   exception values, stack frame locals, extras, tags, breadcrumbs) and replace every 15-digit IMEI with
   `imei:<hash>` and every Kenyan phone number (`+2547...`, `2547...`, `07...`, `01...`) with
   `phone:<hash>`. The hash is BLAKE2b-48 keyed with `RADA_PII_HASH_KEY` when set, so the values stay
   correlatable across events but are not reversible by enumeration when the key is kept out of Sentry.
5. On our own box IMEIs and plates may appear in clear (they are the operational key of the product); phone
   numbers, OTP codes, tokens, request bodies and Daraja payloads are never logged by any process. The
   security track's `docs/security/detection.md` section 1 defines the security event shape; it is the same
   JSON line with an `event` field.
6. Logs stay on the droplet (journald, 500 MB cap, one month) until there is a reason to ship them; Alloy
   can add `loki.source.journal` later without touching the processes.

## Consequences

### Positive
- `journalctl -u rada-listener -o cat | jq 'select(.imei=="3540...")'` answers most questions in one line.
- Release is on every line and on every Sentry event, so a bad deploy is visible from the first error.
- One scrubber covers both the message and structured fields; tested in `tests/ops/test_observability.py`.

### Negative
- No dependency on structlog means the formatter is ours to maintain (about 60 lines).
- A keyed hash still allows an attacker who steals the key to brute-force IMEIs; the key lives only in
  `/etc/rada/env`.
- Hashing phone numbers in Sentry makes support harder when an owner reports a problem; the journal on
  the droplet has the clear value for that case.

### Neutral
- uvicorn must run with `log_config=None` so its loggers propagate to the root handler.

## Alternatives considered

- **structlog**: same result with a dependency and a second configuration surface; rejected for a 60-line
  formatter.
- **Plain text logs**: unreadable once two fields are involved; rejected.
- **Shipping logs to Grafana Loki from day one**: adds egress, quota and a second place to look before
  there is anything to correlate; deferred, the hook exists in Alloy.
- **No Sentry, journald only**: loses grouping, release tagging and the "new error after deploy" alert that
  pre-mortem 1.4 needs; rejected.

## References
- `docs/ops/logging.md` (field reference), `docs/ops/README.md` pre-mortem 1 failures 1 and 4.
- Plan ADR-010, hand-off section 5 backlog item 1.
