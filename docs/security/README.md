# Security documents

| File | What it is for | Read it when |
|---|---|---|
| `threat-model.md` | assets, boundaries, adversaries with ATT&CK mapping, the swarm case, Fool pass deltas, controls with their tests | designing a new surface or deciding whether a control is needed |
| `REVIEW.md` | the per-PR gate, numbered so tests can cite items | before calling any change done |
| `interfaces.md` | what other sessions import from `rada.identity` and `rada.api.security`, with examples | writing a router or a module that needs the actor |
| `detection.md` | the detection catalogue: event, threshold, sink, test per rule | adding a security event or tuning an alert |
| `client-contract.md` | rules for the Fundi, owner web, owner mobile and office clients | starting a client |
| `../adr/0016-*.md`, `0017-*.md`, `0018-*.md` | session design, Argon2 parameters, rate classes and budgets | changing any of those numbers |
| `../../tests/security/` | the regression suite; every test cites a `REVIEW.md` item | always running |

Scope rule for this track: every verification runs against this repository's own processes on `127.0.0.1` and
the local throwaway database. Offensive skills are read as checklists; their tooling is never run.
