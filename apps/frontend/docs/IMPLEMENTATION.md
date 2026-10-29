> Historical implementation note. For the current contract and verified changes, read [REDESIGN.md](REDESIGN.md), [API-INTEGRATION.md](API-INTEGRATION.md), and [VERIFICATION.md](VERIFICATION.md).

# Frontend implementation decisions

The four supplied HTML documents define the owner web, owner mobile, office and technician experiences. The supplied frontend archive defines feature boundaries. The supplied API source is the evidence for data shapes and security behavior.

## Contract evidence

`contracts/backend.snapshot.json` records the API archive digest, inspected source digests, model fields and confirmed HTTP routes. Regenerate it with `python3 tooling/backend_contract.py ../upload/api.zip`; verify it with the same command plus `--check`. The inspector parses syntax and never imports the API.

The attached API implements authentication, `/me`, sessions, device registration and support grants. Its other business modules expose Python models and operations, but their HTTP routers are absent from this snapshot. Domain HTTP bindings therefore live in one explicit integration map and are identified as proposed. They must be reconciled with the completed OpenAPI schema before live integration is accepted. Client response schemas are shared by web and mobile and checked against the supplied model field inventory.

The API uses opaque access and refresh tokens, a nested `{ error: { code, status, request_id, fields? } }` envelope and rotating refresh tokens. The frontend does not decode tokens or calculate authority from role names.

## Boundaries and responsibilities

- Feature domain code owns pure data shapes and view derivations. Application ports describe only the operations the feature needs. Infrastructure implements those ports through the shared HTTP transport. Features do not import one another.
- App composition connects feature adapters. Web and native apps share contracts and pure formatting, while each platform owns navigation, workflow state and presentation.
- The API owns tenant isolation, permissions, installation checks, money matching, operating days, audit history and all authoritative state transitions. `/me.permissions` drives display controls only.
- Web requests use a same-origin BFF with an encrypted HttpOnly, Secure, SameSite cookie. Tokens do not enter browser storage or browser JavaScript. Native tokens use Keychain/Keystore through SecureStore.
- The transport owns deadlines, cancellation, decoding and error classification. Session code owns token rotation. Neither screen components nor the transport decide business-state transitions.

## Invariants and safety

| Invariant                                                     | Frontend control                                              | Authority                                 |
| ------------------------------------------------------------- | ------------------------------------------------------------- | ----------------------------------------- |
| Tenant and vehicle scope                                      | Clear context; no fabricated permission grants                | API/database                              |
| Money is integer cents                                        | Validated safe integers; shared display formatter             | API/database                              |
| An unverified response is not application data                | Runtime response schemas                                      | API contract                              |
| A repeated write cannot silently create a second effect       | Disable pending controls; no automatic write retry            | API idempotency support must be confirmed |
| A stale cash edit cannot overwrite a newer edit               | Preserve the API `version`; surface 409                       | API/database                              |
| A timeout after a write is not reported as failure or success | Show outcome unknown; reload state before resubmission        | API state                                 |
| Installation activation cannot be simulated by the UI         | Render API check results; activation remains a server command | API/database                              |
| Demo records never become live business state                 | Explicit development mode and visible sample-data banner      | Build configuration                       |

No offline mutation queue is enabled until the API supplies an idempotency contract, authorization expiry and reconciliation rules. This is a deliberate safety boundary.

## Dependency failures and operation

Every HTTP call has a deadline and caller cancellation. The frontend does not automatically retry writes, uploads or refresh rotation. Read failures remain local to their screen and offer a reload. A known authorization failure clears the session; an explicit temporary-unavailable response preserves it. An uncertain refresh outcome requires sign-in because the old rotating token may already have been consumed.

Browser refresh is coordinated per session and across tabs; no process-wide request lock is used. The BFF forwards only configured API operations and selected headers to a fixed origin, checks the origin of mutations, bounds bodies and returns a reference ID. Telemetry accepts only a small typed field set, never request bodies, codes, phone numbers, cookies or tokens.

The frontend targets bounded pages and multiple stateless web replicas. It does not fetch all tenant history to build one screen. Larger exports and authoritative aggregates remain API work. Deployment instructions cover configuration, health, key rotation and rollback; startup never changes backend data.

## Verification

The root verification command covers strict TypeScript, formatting/lint, feature dependency boundaries and focused tests for response validation, deadlines, cancellation, safe URLs, error envelopes, session rotation and model drift. Web production builds are checked separately. Live integration remains pending until the completed OpenAPI contract and a running API are supplied.

SOLID is applied through feature ports and separated workflows. DRY is applied to contracts, error handling, transport and formatting. KISS means explicit bindings, no speculative plugin framework, no duplicate client authorization engine and no generic business repository.
