# Nominatim (self-hosted reverse geocoder) and Google Geocoding (optional)

Adapters: `apps/api/rada/adapters/geocoder/nominatim.py` (`RADA_GEOCODER=nominatim`, first choice) and
`apps/api/rada/adapters/geocoder/google.py` (`RADA_GEOCODER=google`, optional). Port:
`apps/api/rada/adapters/geocoder/port.py` (`Geocoder.reverse(lat, lon) -> Place(name, kind, source)`). Contract
tests: `apps/api/tests/adapters/geocoder/contract.py`, run against the fake and both providers in replay mode.

## What the port promises

- `Place.name` is the human label for a turn point ("Kencom Bus Station", "Moi Avenue", "Westlands"); an empty
  name means nothing is there (open ground, water) and the app shows coordinates. No error is raised for that.
- `Place.kind` is one of `stage | road | suburb | town | poi | area | unknown`; provider categories are mapped
  inside the adapter and an unseen category becomes `unknown` and is counted, never raised.
- `Place.source` is the adapter name, so a learned place remembers which provider named it.
- A lost response is temporary, not indeterminate: reverse geocoding has no side effect, so a retry is always safe.
- `select(settings)` returns `with_cache(with_rate_limit(with_retry(adapter)))`. Cache hits never consume a rate
  token. The cache key rounds to four decimals (about eleven metres), so every turn point is geocoded once per
  `RADA_GEOCODER_CACHE_TTL_SECONDS` (default thirty days). The app may pass its own `CacheStore` (for example one
  backed by `fleet.learned_places`) to `select(settings, store=...)`.

## Settings

| Setting | Default | Notes |
|---|---|---|
| `RADA_GEOCODER` | `fake` | `nominatim`, `google`, `none` or `fake`; unknown names fail at start-up with the valid list. `none` (`geocoder/none.py`) names no place and calls nothing, so `select` returns it without the cache, rate limit or retry; it is production's value until a provider is vetted (Sprint Z, 2026-10-30). Never `fake` in production: it invents "Grid R… C…" names |
| `RADA_NOMINATIM_URL` | `http://127.0.0.1:8080` | plain http only to loopback; any other host must be https and a hostname, never an IP literal (SSRF guard) |
| `RADA_GEOCODER_RATE_PER_SECOND` | `1.0` | token bucket; the public Nominatim policy is one request per second, a self-hosted container can go higher |
| `RADA_GEOCODER_CACHE_TTL_SECONDS` | `2592000` | thirty days |
| `RADA_GOOGLE_GEOCODING_API_KEY` | none | required only for `google`; travels as the `key` query parameter to `maps.googleapis.com` only |

## Nominatim adapter

Calls `GET {base}/reverse?lat=&lon=&format=jsonv2&zoom=18&addressdetails=1` with `User-Agent: rada/0.1
(ops@priori.co.ke)` (the Nominatim usage policy requires an identifying agent even on your own instance) and
`GET {base}/status?format=json` for the health probe (`status: 0` means healthy; the detail carries
`data_updated` so ops can see import freshness).

Category mapping (OSM `category`/`type` to `kind`): `public_transport/*`, `*/bus_stop`, `*/bus_station`,
`*/platform`, `*/stop_position`, `*/station`, `*/taxi` are `stage`; `highway/*` is `road`; `place/city|town|
village|hamlet|municipality` is `town`; `place/suburb|neighbourhood|quarter|residential|city_block|borough|locality`
is `suburb`; other `place/*` is `area`; `amenity|shop|building|office|tourism|leisure|healthcare|education` is
`poi`, except that `amenity/fuel`, `amenity/car_wash` and `shop/car_repair` are `fuel`, `car_wash` and `garage`, and a
POI with no name of its own is `area`, so an unnamed car park is no landmark; `boundary|landuse|natural` is `area`.
Name: `name`, else the first of `road`, `pedestrian`,
`neighbourhood`, `suburb`, `quarter`, `village`, `town`, `city`, `county`, `state` in `address`, else the first
component of `display_name`.

A `404` or a `200` with `{"error": "Unable to geocode"}` is "nothing there". `5xx` and `429` are temporary (with
`Retry-After` honoured); `403` (usage policy block on a public instance, or a reverse proxy rule) is permanent.

### Running it on the droplet (handed to the ops track)

The compose file and the Kenya extract instructions are in `docs/handoffs/requests-to-ops.md` (ops owns
`deploy/`). Summary: the `mediagis/nominatim:4.5` image, `PBF_URL` pointing at the Geofabrik Kenya extract
(about 1 GB download, 6 to 8 GB on disk after import, one to two hours to import on the upgraded droplet),
`REPLICATION_URL` for daily updates, port 8080 bound to `127.0.0.1` only, a named volume for the database,
`IMPORT_STYLE=address`, and `NOMINATIM_QUERY_TIMEOUT=10`. The adapter's default URL matches that binding.

Zoom 18 is the first that returns anything smaller than a street. Checked on the public service on 2026-11-06 at six
public fuel and car wash points in Nairobi: zoom 17 answered with the road every time, and zoom 18 answered with a
place on the site five times out of six, four of them the fuel station or car wash itself and one a restaurant
beside the pumps. A point 30 m off a pin can still come back as the road. Where OSM has no such place, the road name
comes back.

### The public service (`https://nominatim.openstreetmap.org`)

The provider chosen for production on 2026-11-06. Its usage policy (operations.osmfoundation.org/policies/nominatim/,
read the same day) allows a one-off `radactl zones auto` per tenant and rules out the worker:

- Leave `/etc/rada/env` on `RADA_GEOCODER=none`, and set the two values only in the shell that runs the command, after
  loading the file, as root:
  ```
  set -a; . /etc/rada/env; set +a
  export RADA_GEOCODER=nominatim RADA_NOMINATIM_URL=https://nominatim.openstreetmap.org
  /opt/rada/current/.venv/bin/radactl trips compare --tenant <tenant> --days 28 --new-zones
  ```
  That prints the zones `radactl zones auto` would build, then each day as it runs today, as publishing those zones
  alone would make it under engine 2, and under engine 3 on the same zones. It publishes nothing and changes no trip;
  only the provider's answers stay, in `fleet.place_cache`, which live trips do not read. `zones auto --yes` publishes,
  in the same shell, and a second run only asks about cells it has not seen. Run it at a quiet time and watch memory.
- The worker must not use this service. Its place learner would send each turn-back and long-stop point, exact and at
  the moment the trip closed, and the policy holds anything long-running or regular to 4 requests a minute.
- "Please do not submit personal data or other confidential material": a night spot may be someone's home, so
  `autozones._ask` never sends one. Only a zone's coordinates and the identifying User-Agent travel, with no vehicle,
  plate or owner.
- One thread at no more than one request a second, which `select` already enforces, and results cached, which
  `fleet.place_cache` does. A second run only asks about cells it has not seen.
- Credit: "Applications that incorporate such a geocoder must credit OpenStreetMap", visible without interaction. The
  web shell's footer carries it on every page and links to the copyright page. A native app needs the same before it
  shows these names.

## Google Geocoding adapter (optional)

Calls `GET https://maps.googleapis.com/maps/api/geocode/json?latlng=lat,lon&result_type=bus_station|transit_station|
route|neighborhood|sublocality|locality|point_of_interest|establishment&language=en&key=...`. Statuses:
`OK` and `ZERO_RESULTS` are results; `OVER_QUERY_LIMIT`, `OVER_DAILY_LIMIT`, `UNKNOWN_ERROR` are temporary (the
first two with `retry_after=60`); `REQUEST_DENIED`, `INVALID_REQUEST` are permanent; anything else is temporary and
counted as unknown. Type mapping: `bus_station|transit_station` stage, `route` road, `neighborhood|sublocality`
suburb, `locality` town, `point_of_interest|establishment` poi, `administrative_area_level_*` area.

The health probe is a real reverse of a fixed Nairobi point, so it costs one billable request; keep the canary
interval in mind. Pricing is per request after the monthly free quota; the cache and rate limiter are the budget
controls, there is no cost meter for geocoding.

## Fake adapter

`FakeGeocoder` answers with deterministic grid names (`Grid 08871-21681`, kind `area`) so tests and the canary get
stable labels without a provider, and lets a test pin a place (`add(lat, lon, name, kind)`) or declare a spot
empty (`nothing_at(lat, lon)`).

What the caller and the operator see for each failure: [failure-modes.md](failure-modes.md).

## Provenance and limits

- Cassettes are `source: handwritten-from-docs` dated 2026-10-16: shapes follow the Nominatim `jsonv2` reverse
  documentation and the Google Geocoding reverse documentation. Record real ones against the self-hosted container
  once it runs (a `source: self-hosted` label is accepted by the tests).
- Replay proves the adapter handles what the provider documented; drift is the canary's job (ops).
- OSM coverage of matatu stages is uneven outside Nairobi and Mombasa; expect `road` kinds and let learned places
  fill the gap.
