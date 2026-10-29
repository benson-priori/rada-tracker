# Frontend integration design

The API's checked-in OpenAPI is the source for served HTTP contracts. Python domain records are retained only as evidence for proposed workflows; they are not an HTTP response contract. No backend business rules are changed in this frontend delivery.

## Responsibilities

- App hosts compose screens, navigation and platform interactions.
- Features own their domain view types, application ports and HTTP adapters. A feature cannot import another feature or an app host.
- Shared packages cannot depend on features or app hosts. Pure domain modules cannot import application, infrastructure or UI frameworks. The AST boundary checker and its negative test enforce these directions.
- Generated API schemas validate HTTP responses and request/query shapes. The binding map reconciles methods and path templates with generated routes. The BFF refuses proposed routes.
- UI components render. Hooks own cancellation and request state; adapters translate the actual paging contract. No generic business repository or speculative plugin system is introduced.

## Invariants and failure behavior

| Invariant                                                          | Frontend enforcement                                                                                         | Server authority                                                |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------- |
| A business selection does not grant access                         | Tenant selection is context, private views reset on changes                                                  | Every route and stored procedure checks actor, tenant and scope |
| Absent money is not zero                                           | Nullable generated schemas and exact integer display                                                         | Report SQL masks money the member cannot see                    |
| Bounded reads do not promise another page                          | `boundedPage` metadata, no fabricated cursor                                                                 | Each endpoint's documented limit and filters                    |
| Vehicle report pages cover one stable date range                   | The server's latest operating date anchors `to` for subsequent pages; `after_plate` passes through unchanged | Report query and scope checks                                   |
| A successful decode reflects HTTP fields                           | Generated `VehicleOut`, `TrackerOut`, `FleetOut`, `MemberOut`, profile and report projections                | OpenAPI and actual route tests                                  |
| A missing service is not an empty fleet or an all-clear alert feed | Hide unserved workflows in live navigation; show explicit unavailability on direct access                    | Only implemented routes are allowlisted                         |
| A failed write might have committed                                | No automatic mutation replay, pending guards and reload after conflict/uncertainty                           | Version and idempotency contracts where the API supplies them   |
| A role label is not authorization                                  | Permission-driven display only                                                                               | API/database gates                                              |

Requests have existing deadlines and cancellation. Reads can refresh a session once; writes are not automatically replayed. Temporary failures render a support reference and a retry control. No new offline write queue, financial transition, fleet-status mutation or membership edit is introduced while the backend's concurrency and missing-router findings remain open.

## Checks

`npm run verify` runs generated-contract drift, ESLint, architecture/sink checks, Prettier, shared/adapter/quality tests and type checks for all four apps. `npm run verify:all` also builds both web hosts and runs browser tests. Mobile bundles are exported separately for Android and iOS; bundling does not replace device testing.

Browser fixtures exercise published HTTP projections and UI states. They do not prove provider integration. The independent API suite ran against disposable PostgreSQL and is reported separately. Physical-device security, live SMS/M-Pesa and tracker tests remain release requirements.

Linting enforces measurable rules such as import order, blank lines, braces, unsafe values, promises, hook dependencies and selected accessibility issues. SOLID, DRY, KISS, safety, operability and scalability also require design review and behavioral tests; no linter can certify them by enabling every rule.

## Alert exposure

`GET /alerts` passes a bounded keyset filter into the existing SQL procedure, requesting at most one extra row to detect another page. The cursor carries a timestamp and identifier; every request independently proves tenant and vehicle scope. An edited cursor grants no authority. Response projections exclude the internal payload and tenant identifier.

Acknowledgement delegates to a row-locked SQL operation: repeats return the acknowledged record with one audit entry, and resolved alerts return 409. These server guarantees supply its concurrency protection. The HTTP request accepts an empty object and rejects client-defined actor, tenant, status or timestamps. Both clients block another write after an uncertain result until they reload authoritative state.
