# Rada frontend

Four app hosts follow the supplied owner web, owner mobile, office and technician references. Feature packages follow the supplied frontend scaffold and backend module boundaries. The API remains the authority for permissions, tenant isolation, operating days, payment matching and installation activation.

This is an implementation for integration and further development. It has not passed full framework or device verification. See [verification](docs/VERIFICATION.md) before deployment.

## Applications

| Host | Framework | Current journeys |
| --- | --- | --- |
| `apps/web/owner` | Next.js App Router | OTP sign-in, fleet, positions, trips, alerts and acknowledgement, reports, versioned cash entry, zones, people, session review and revocation |
| `apps/web/office` | Next.js App Router | Staff password and TOTP sign-in, customer views, packages, tracker inventory, installations, technicians, staff and audit views |
| `apps/mobile/owner` | Expo / React Native | Device enrollment and OTP sign-in, fleet, alerts, reports, cash review and entry, account and business selection |
| `apps/mobile/technicians` | Expo / React Native | Assigned jobs, tracker barcode/manual scan, before/after camera evidence, four server checks, foreground GPS evidence, confirmed activation and recovery after uncertain results |

Administrative editing, customer onboarding, unmatched-payment assignment, exports, notification delivery, commercial map integration and local PIN/biometric lock are outstanding. Offline writes are disabled. The office application currently provides read workflows. [Integration](docs/API-INTEGRATION.md) explains the contracts needed to finish these areas.

## Run locally

Use Node 24; the minimum version is 22.13. The root uses npm workspaces.

```sh
npm install
npm run dev:owner
```

The owner web app opens on port 3000. Run `npm run dev:office` for port 3001. Development defaults to visibly labelled sample data. Sample changes remain in memory and reset on reload. Production builds reject an explicit demo setting and never use the development sample branch.

For live web development, set these variables in the relevant app's `.env.local`, or supply them through the process environment:

```dotenv
NEXT_PUBLIC_DATA_MODE=live
RADA_API_BASE_URL=https://your-api.example
RADA_WEB_ORIGIN=http://localhost:3000
RADA_SESSION_KEY=your-unique-64-hex-character-key
```

Use port 3001 in the office origin. Generate the session key with `openssl rand -hex 32`. Keep it server-side. The root `.env.example` is a reference; Next.js reads environment files in each app directory. Deployed origins and API endpoints require HTTPS. HTTP is allowed only for explicit localhost development.

```sh
npm run dev:mobile-owner
npm run dev:technicians
```

For mobile, set `EXPO_PUBLIC_API_BASE_URL` in the app environment to the public HTTPS API origin. Without it, development uses sample data. A release build requires it. This variable contains an origin, never a secret. Verify camera, Keychain/Keystore, location, keyboard and lifecycle behavior on physical devices and simulators.

Dependency installation in the authoring environment returned npm registry HTTP 403. This archive contains no installed dependencies or fabricated lockfile. Resolve installation, generate and review the lockfile, and complete the checks below before release.

## Checks

```sh
npm test
npm run check:source
npm run contracts:check
npm run verify
npm run build:web
```

`npm test` runs actual shared transport/session code and real Zod schemas, feature adapters, sample workflows and pure chart calculations. It does not simulate a complete browser or device. Source checks validate syntax, local imports, dependency declarations, feature boundaries and selected prohibited sinks; they do not replace TypeScript or a security scanner.

To compare against a supplied backend archive:

```sh
python3 tooling/backend_contract.py /path/to/api.zip --check
```

The snapshot records 15 implemented HTTP routes and 99 model field inventories. Twenty-five domain schemas are generated from that evidence. Business HTTP bindings are explicitly proposed in `packages/contracts/src/operations.ts`; they are not generated OpenAPI endpoints.

## Structure and ownership

| Directory | Responsibility |
| --- | --- |
| `apps/` | Platform navigation, screen workflows and feature composition |
| `features/` | Pure domain types, application ports and HTTP adapters, exposed through one entry point per feature |
| `packages/contracts` | Shared runtime schemas, types, operation bindings and bounded queries |
| `packages/api-client` | HTTP deadlines, decoding, failure classification and opaque-token sessions |
| `packages/web-bff` | Web authentication and allowlisted API forwarding; encrypted HttpOnly cookies |
| `packages/native-runtime` | Secure device/session storage, session lifecycle and native data hooks |
| `packages/ui-web`, `packages/ui-native` | Platform controls and presentation helpers |
| `packages/design-tokens`, `packages/format` | Visual values and exact display formatting |
| `packages/access`, `packages/context` | Display permissions and actor context; no client authorization engine |
| `packages/demo-data` | Synthetic fixtures and a schema-checked development transport |
| `packages/observability` | Optional typed metadata recorder; no analytics service is configured |
| `packages/sync` | Documents the deferred offline-write boundary |
| `contracts/`, `tooling/`, `tests/` | Backend evidence, reproducible checks and fault/contract tests |

Features never import other features. App composition connects them. Money remains safe integer cents, missing money remains `null`, writes are never retried automatically, and cash edits retain the server version. SOLID, DRY and KISS guide these boundaries without a generic business repository or duplicate authorization rules.

Read [implementation decisions](docs/IMPLEMENTATION.md), [integration](docs/API-INTEGRATION.md), [operations](docs/OPERATIONS.md) and [verification](docs/VERIFICATION.md) before extending a feature.
