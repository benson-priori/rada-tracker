# audit

Owns the frontend read contract and gateway for audit. Domain data comes from the reviewed shared backend contract. Screens and workflow state remain in app hosts.

Application ports depend on pure contracts. Infrastructure implements those ports with the shared HTTP transport. The single public entry point is `src/index.ts`; no other feature may import this feature or its internal files. The API enforces authorization and business transitions.

The gateway reads `GET /staff/audit` (super admins, `audit_view_all`) newest first, one keyset page at a time: the page's `before` is the next page's cursor. The free-form `meta` reaches screens as one line of plain text from `auditDetails`, and screens render it as text, never as markup. Responses are runtime validated.
