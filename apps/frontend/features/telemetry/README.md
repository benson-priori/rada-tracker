# telemetry

## Ownership

Describe what this capability owns, its public operations, and required ports.

## Dependency rules

- domain/: its own domain code; no framework, storage, or network dependencies.
- application/: its domain, its ports, and approved shared interfaces.
- application/ports/: interfaces required by application use cases.
- infrastructure/: implementations of ports using approved shared infrastructure.
- tests/: workflow and adapter verification.
- src/index.ts: the only public entry point.

Do not import other features or their internal files.
Connect features through ports in the host application's composition layer.
Keep screens and platform-specific presentation in the host applications.
The API owns authoritative authorization and business-state transitions.
