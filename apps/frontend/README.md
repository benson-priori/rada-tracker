# Rada frontend

Owner web, office web, owner mobile and technician apps share HTTP contracts and pure rules. Each platform owns its navigation, presentation and device interactions. The API/database remain responsible for permissions, tenant isolation, money, installation activation and authoritative state changes.

## What this delivery changes

- Reconciles served fleet, reports, team, customer, staff and tracker reads with the API's generated HTTP schemas. Internal domain fields are not assumed to appear on the wire.
- Exposes the existing alert list and acknowledgement through thin API routes with database keyset paging, tenant/vehicle-scope checks, strict request shapes and a public response projection.
- Adds profile and session metadata, membership dates and invitations, tracker SIM attestation and command history, rejected connections, staff authentication setup, and per-vehicle report breakdowns.
- Uses the API's 1–31-day report range and `after_plate` pagination. Bounded lists do not invent a next-page cursor or a total count.
- Adds trip CSV preparation and download for members with export permission. Downloads use the displayed operating-day anchor and period, validate UTF-8/media type, stop at 8 MiB, support cancellation and release prepared files when the report context changes.
- Keeps proposed workflows out of live navigation. Sample mode still demonstrates them, with a visible sample-data banner; it does not turn them into served APIs.
- Adds ESLint, Prettier, explicit architecture checks and negative quality tests. Formatting, imports, blank lines, braces, promises, unsafe values, hook dependencies and selected accessibility checks fail verification.

The repository includes the alert API exposure from the earlier sprint. Sprint 5 uses the existing trip export endpoint and makes no API, database, deployment or backend dependency changes.

This is a tested development delivery, **not a production release approval**. See [design decisions](docs/REDESIGN.md).

## Run locally

Use Node 24 (`.nvmrc` records the project version); the manifest minimum is Node 22.13. The workspace uses npm and a committed lockfile. Python 3 is needed for the existing contract-evidence check.

```sh
npm ci
npm run dev:owner
# In another terminal:
npm run dev:office
```

Owner web uses port 3000; office uses 3001. Development defaults to visibly labelled sample data. Sample changes stay in memory and reset on reload. Production rejects an explicit demo setting and does not use this development branch.

For live web development, supply these variables through the process environment or the relevant app's ignored `.env.local`:

```dotenv
NEXT_PUBLIC_DATA_MODE=live
RADA_API_BASE_URL=https://your-test-api.example
RADA_WEB_ORIGIN=http://localhost:3000
RADA_SESSION_KEY=
```

Use port 3001 for the office origin. Generate a unique session key securely; never commit it. Deployed API endpoints and origins require HTTPS. Explicit localhost HTTP is allowed for development. Browser credentials remain in encrypted HttpOnly cookies, not JavaScript storage. The BFF forwards only allowlisted served operations and validated tenant context.

```sh
npm run dev:mobile-owner
npm run dev:technicians
```

For mobile, `EXPO_PUBLIC_API_BASE_URL` selects a live HTTPS API. Without it, development uses labelled samples; release builds require it. It is a public origin, not a credential. SecureStore protects enrolled device/session credentials. Camera and foreground location are requested for their actions. Offline writes are disabled.

Each mobile app has an `eas.json`: `development` (a dev client, internal APK, labelled samples unless you set the API origin), `preview` (internal APK against `https://api.radatrack.veripay.ke`) and `production` (Play app bundle and App Store build, build number raised by EAS). Before the first build, run `eas init` in each app folder to link the Expo project, then `eas credentials` for the signing keys; neither is in the repository. The development profile needs `expo-dev-client`, which is not installed yet. Changes that leave the native side alone can go to phones without a store build: see [Updating the phone apps without the store](../../docs/runbooks/mobile-updates.md).

The API serves the technician's whole installation flow under `/jobs`: the job list, scan, identify, live checks, before and after photos (one JPEG or PNG of at most 5 MiB each, typed by its own bytes, re-encoded without its metadata and stored on the API host), returning a job, and activation, which asks the phone to confirm it is the technician's own device first and which the database confirms in one transaction. No physical device has run it against the live API yet. Both mobile apps lock on a cold start with a saved sign-in and after five minutes in the background. The lock screen lies over the open screens, so the user carries on where they left off once the phone's fingerprint, face or PIN unlocks it. A phone with no screen lock is not let in. The phone's own PIN stands in for the contract's six-digit app PIN, which is not built yet. Screenshots are blocked on owner Hesabu and its cash entry only; sign-in, the lock screen and Account allow them. Release builds pin the API's certificate chain to the SPKI SHA-256 hashes in `EXPO_PUBLIC_API_PINS` in each app's `eas.json`: the ISRG Root YE, X2 and X1 keys, so the connection passes while any one of them is still in the chain. A build without at least two valid pins and an `EXPO_PUBLIC_API_PIN_EXPIRY` date does not start. API calls go through React Native's own fetch, which the pinning library hooks; if pinning cannot start, or the API redirects to another origin, the call fails rather than going out unpinned. From 30 days before the expiry the apps ask the user to update, and after it they stay pinned. A failed pin shows a notice until the app restarts. Samples mode makes no network calls, so it still runs offline. To rotate the pins, read the live chain with `openssl s_client -connect api.radatrack.veripay.ke:443 -showcerts`. Work out each certificate's pin with `openssl x509 -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64`. Keep at least two pins that are still in the chain, move the expiry forward, and get both apps onto every phone before the old expiry, by an update or a store build. None of this has run on a physical device.

## Verify

```sh
npm run verify
npm run build:web
npx playwright install chromium
npm run test:e2e
```

`npm run verify:all` runs the source, web/mobile build and browser sequence. `npm run verify:release` also enforces the dependency audit at high severity. Expo CLI uses the application's patched Zod through a scoped override, with regression tests for its plugin/MCP schemas and bounded collection validation. The upstream `deepmerge` advisory remains visible at low severity. In the cloud workspace, `RADA_CHROMIUM_PATH=/usr/bin/chromium npm run test:e2e` uses the installed Chromium. The browser runner starts both web hosts itself and refuses to reuse unrelated servers. Test credentials are generated in memory; UI tests use synthetic HTTP fixtures. The BFF rejection tests use actual local route handlers.

Mobile bundles can be checked independently from each app directory:

```sh
CI=1 EXPO_OFFLINE=1 npx expo install --check --npm
EXPO_OFFLINE=1 npx expo export --platform android --platform ios --max-workers 2
```

Offline SDK checks compare against the installed SDK's bundled expectations; they do not establish the latest upstream compatibility matrix. Bundling is not device testing.

## Contracts and structure

`packages/api-client/openapi.json` contains the reviewed API's 62 schemas and 52 operations. The backend's `radactl api openapi` writes it; `npm run contracts:generate` produces runtime Zod validators and types. `npm run contracts:check` fails on drift. The older dataclass inventory remains evidence for proposed routes only.

- `apps/`: web/mobile hosts and screen composition.
- `features/`: one public entry point per feature, with domain, ports and HTTP adapters.
- `packages/contracts`, `api-client`: generated wire contracts, request deadlines and response/error decoding.
- `packages/web-bff`, `native-runtime`: platform session boundaries.
- `packages/ui-web`, `ui-native`: controls and presentation.
- `packages/access`, `context`, `format`, `design-tokens`, `observability`: small shared concerns.
- `packages/demo-data`: synthetic development fixtures.
- `tests`, `tooling`: transport/contract/quality/browser checks and boundary enforcement.

Features cannot import other features or app hosts. Shared packages cannot import features or app hosts. Domain code cannot import outer layers. SOLID, DRY and KISS also require review; no linter can certify these principles merely by enabling every available rule.

See [API integration](docs/API-INTEGRATION.md), [redesign](docs/REDESIGN.md), and [operations](docs/OPERATIONS.md).

Sprint 6 adds profile and session control to owner/office web and both mobile apps. Account access is independent of business permissions. Revocations require confirmation and a fresh read after failure.
