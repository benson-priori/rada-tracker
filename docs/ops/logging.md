# Logging

Decision: ADR-0020. Implementation: `rada.ops.observability`. Every process calls `configure("<process>")`
first; everything else is `logging.getLogger(__name__)` as usual.

## One line per event

```json
{"imei":"354002395635202","ts":"2026-10-16T08:04:46.123Z","level":"info","logger":"rada.listener","msg":"354002395635202 ACK 1 record(s), codec 0x08, 1 new","process":"listener","release":"3f9a1c2b7d4e","pid":1234}
```

| Field | Always | Meaning |
|---|---|---|
| `ts` | yes | UTC, millisecond precision, `Z` suffix |
| `level` | yes | `debug`, `info`, `warning`, `error`, `critical` |
| `logger` | yes | Python logger name (`rada.listener`, `rada.ops.health`, `uvicorn.error`, ...) |
| `msg` | yes | the rendered message |
| `process` | yes | `listener`, `api`, `worker`, or the `radactl` subcommand (`ops-backup`, `canary`) |
| `environment` | on Sentry events | `dev`, `test`, `test-drive`, `staging` or `production`; a closed set, because adapter selection reads it (see `deploy/env.example`) |
| `release` | yes | git sha of the running release (`RADA_RELEASE`, the `RELEASE` file written by `deploy.sh`, `git rev-parse`, or `dev`) |
| `pid` | yes | process id, useful when a unit restarts |
| `exc` | on exceptions | formatted traceback |
| `imei` | when known | the tracker; set with `bind(imei=...)` for a session or `extra={"imei": ...}` for one line |
| `tenant_id` | when known | tenant uuid |
| `request_id` | api | per-request id (set by the API layer) |
| `actor_id`, `route`, `status`, `object_id`, `event` | api security events | shape defined in `docs/security/detection.md` section 1 |
| `job` | worker | scheduled job slug (same as the healthchecks slug) |
| `peer` | listener | `ip:port` of the tracker connection |
| `slug`, `state` | ops | healthchecks ping outcome lines |

Any other key passed through `extra=` or `bind()` appears as-is. Base fields win on a name clash.

## Conventions

- Prefer structured fields to interpolation: `log.info("ACK", extra={"imei": imei, "records": n})` beats
  `log.info("%s ACK %d", imei, n)`. Existing listener lines keep their format; the collector and the
  `imei` field make them searchable either way.
- Bind per-task context once: `with bind(imei=imei, peer=peer): ...` inside the session loop; everything
  logged in that task carries the fields, including lines from libraries.
- Levels: `error` is something a person must act on (and reaches Sentry); `warning` is something that
  degrades and self-heals (rejected IMEI, timeout, retry); `info` is business events and lifecycle;
  `debug` is off in production.
- Never log phone numbers, OTP or TOTP codes, session tokens, passwords, request bodies, Daraja or SMS
  payloads, DSNs. IMEIs and plates are allowed on our own box. `scrub_text` exists for the rare case
  where a free-text field from outside must be logged.
- Local development: `RADA_LOG_FORMAT=text` prints `time level logger msg key=value ...`.

## Reading logs on the droplet

```
journalctl -u rada-listener -o cat --since -1h | jq -c 'select(.level!="info")'
journalctl -u rada-api -o cat | jq -c 'select(.imei=="354002395635202")'
journalctl -u rada-worker -o cat | jq -c 'select(.job=="nightly-hesabu")'
journalctl -k | grep rada-out-drop        # firewall drops (ADR-0023)
```

journald keeps 500 MB or one month, whichever comes first (`deploy/journald-rada.conf`).

## Sentry

Enabled when `RADA_SENTRY_DSN` is set (the plain `SENTRY_DSN` also works). `send_default_pii=False`;
`before_send` and `before_breadcrumb` walk the whole event and replace IMEIs with `imei:<hash>` and Kenyan
phone numbers with `phone:<hash>` (BLAKE2b-48 keyed with `RADA_PII_HASH_KEY`). Every event carries the
`process` tag, the release and the environment, so Sentry's "new issue in release X" alert is the first
signal of a bad deploy. ERROR and above become events; INFO and above become breadcrumbs.

## Tests

`tests/ops/test_observability.py` asserts the field set, context binding and nesting, the phone and IMEI
scrubbing in nested structures, the Sentry event path through a recording transport, and the release
resolution order.
