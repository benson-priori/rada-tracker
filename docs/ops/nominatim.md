# Self-hosted Nominatim

The `Geocoder` port's `nominatim` adapter turns a turn-back point into a place name once, and the result is
stored in `fleet.learned_places`, so this service is consulted rarely and never on the ingest path. Ops owns
the container; the adapter and its contract belong to track A (`docs/integrations/nominatim.md`).

Requested by the adapters track; the compose file is `deploy/nominatim/docker-compose.yml`. Nothing here has
run yet: this machine has no Docker, so the first execution is on the droplet.

## Decisions

**Host networking, Docker's firewall off.** `deploy/nftables.conf` starts with `flush ruleset`, so every
nftables reload would remove the forward and NAT rules Docker installs for a bridge network, and the container
would lose outbound access somewhere between reloads. Instead the bootstrap writes
`{"iptables": false, "ip6tables": false}` into `/etc/docker/daemon.json` and the container runs with
`network_mode: host`, listening on `127.0.0.1:8080`. The host's input policy already drops 8080 from outside,
the adapter reaches it over loopback, no forward rule exists to be clobbered, and the firewall stays the single
place where egress is decided. The cost is that the container shares the host's network namespace, which is
acceptable for a service that answers only on loopback.

**`download.geofabrik.de` is a core egress host, not a deploy-time one.** Replication pulls a daily diff on the
container's own schedule, which never coincides with a deploy window, so the name sits in the core set in
`deploy/dnsmasq-rada.conf.tmpl`. The Docker registry hosts stay in the deploy-only set, because an image is
pulled only when a person is deploying.

**Not selected for the first test drive.** `RADA_GEOCODER=fake` until trips and learned places ship; the ingest
path needs no geocoding. The alternative to this container is `RADA_GEOCODER=google`, which is billable per
request and whose only cost controls are the adapter's cache and rate limiter.

## Import, once

Budget one to two hours on a 2 vCPU / 4 GB droplet, about 1 GB downloaded and 6 to 8 GB written. Do it in a
`tmux` session, and not while a deploy or the nightly backup is running.

```
printf 'NOMINATIM_DB_PASSWORD=%s\n' "$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-32)" > /etc/rada/nominatim.env
chmod 0600 /etc/rada/nominatim.env
tmux new -s nominatim
docker compose --env-file /etc/rada/nominatim.env -f /opt/rada/current/deploy/nominatim/docker-compose.yml up -d
docker compose -f /opt/rada/current/deploy/nominatim/docker-compose.yml logs -f nominatim
```

The log ends with "Nominatim is ready to accept requests". Then:

```
curl -fsS 'http://127.0.0.1:8080/status?format=json' | jq .
curl -fsS 'http://127.0.0.1:8080/reverse?format=jsonv2&lat=-1.2864&lon=36.8172' | jq .display_name
```

`status` must report `"status": 0` and a `data_updated` timestamp. That is exactly what the adapter's
`healthcheck()` calls, so if this answers, the adapter is healthy.

The database password is a throwaway for the container's internal PostgreSQL. It never leaves the host and is
unrelated to the Rada database, but `/etc/rada/nominatim.env` still goes in the break-glass kit, because a
rebuild without it means a fresh two-hour import.

## Sizing and the disk

| Item | Figure |
|---|---|
| Kenya extract download | about 1 GB |
| Volume after import | 6 to 8 GB, budget 10 GB with growth |
| Memory | `shm_size: 1g`, container limit 2 GB; if the import is killed, set `THREADS=1` |
| Import time | 1 to 2 hours at `THREADS=2` |

The droplet disk alert (`docs/ops/alerts.md` rule 18) covers the volume, because Docker volumes live under
`/var/lib/docker` on the same filesystem. Check the headroom **before** starting an import: an import that
fills the disk takes the listener's database with it.

## Health, canary and alerts

The canary gains a step when the geocoder is selected:

```python
from rada.adapters import geocoder, startup
canary.add_step("geocoder", lambda: startup.check_all([geocoder.select(settings())]))
```

`check_all` returns `HealthResult(ok, "nominatim", "data updated <timestamp>", latency_ms)`. Two alerts,
added to `docs/ops/alerts.md` as rules 31 and 32:

- geocoder unhealthy for ten minutes: Notify, this page.
- `data_updated` older than three days: Notify, this page. Replication fails quietly, so staleness needs its
  own signal rather than relying on the health check passing.

## When it fails

| Symptom | Cause | Do |
|---|---|---|
| import killed part way | memory | `THREADS=1`, start again; the volume is rebuilt from scratch |
| `status` returns non-zero | import incomplete or database broken | read the container log; a failed import is recovered by removing the volumes and importing again |
| `data_updated` stops advancing | replication blocked | check that `download.geofabrik.de` resolves and is in the core set: `getent ahostsv4 download.geofabrik.de`, `nft list set inet rada egress_core` |
| the adapter reports `GeocoderTemporary` on every point | container down, or the URL is not loopback | `docker compose ps`; the adapter accepts plain http only to loopback |
| disk alert fires soon after an import | the volume is where it went | `du -sh /var/lib/docker/volumes/*`; retention on Rada's own tables will not help here |

Removing the container is safe: learned places are already stored, and the adapter falls back to
`RADA_GEOCODER=fake` or `google` with one setting and a worker restart.
