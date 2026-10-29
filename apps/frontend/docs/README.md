# Frontend documentation

`features/` mirrors `apps/api/rada/` module for module. Each feature has a domain, an application layer with ports,
infrastructure, tests and a single `src/index.ts` entry point. Features never import each other; the host apps
under `apps/` compose them. The API owns authorization and business-state transitions; a feature renders,
validates shape at the edge and calls `packages/api-client`.

## The one contract

`packages/api-client/openapi.json` is written by `radactl api openapi` (run from `apps/api`), and the API's
`tests/api/test_openapi.py` fails when it is stale. `npm run contracts:generate` turns it into
`packages/contracts/src/generated/api.ts`: a Zod schema and type per component, the query shape per operation and
`apiRoutes`, the list of every route the API serves. Types for landed routes come from there, never by hand.
`npm run contracts:check` fails when the generated file drifts from the document.

`packages/contracts/src/generated/models.ts` is older evidence, generated from the Python model annotations in
`contracts/backend.snapshot.json`, for screens whose routes have not landed. Move a screen to the generated API
types when its routes land, and drop the matching proposed binding in `packages/contracts/src/operations.ts`.

## Source

The tree was placed on 2026-10-28 from a helper's delivery, `rada-frontend-2026-10-27.zip` (sha256
`bf7a7228dae098cf186dcc784c0db9b87c859cf807daa322e1b905958c783f30`). All 273 files matched its `SHA256SUMS` before
placement. Its checkpoint note is [CHECKPOINT-2026-10-27.md](CHECKPOINT-2026-10-27.md).

- [Project setup and coverage](../README.md)
- [Architecture and invariants](IMPLEMENTATION.md)
- [Backend integration](API-INTEGRATION.md)
- [Deployment and operation](OPERATIONS.md)
- [Applied checks and remaining verification](VERIFICATION.md)
- [Security review of the delivery](reviews/2026-10-27-security.md)
