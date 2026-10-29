# payments

Owns the frontend read contract and gateway for payments. Domain data comes from the reviewed shared backend contract. Screens and workflow state remain in app hosts.

Application ports depend on pure contracts. Infrastructure implements those ports with the shared HTTP transport. The single public entry point is `src/index.ts`; no other feature may import this feature or its internal files. The API enforces authorization and business transitions.

The default domain route is a proposed binding because the supplied API snapshot does not publish this HTTP router. Update the confirmed path in packages/contracts/src/operations.ts without changing screens or domain code. All lists request bounded pages; responses are runtime validated.
