# Offline synchronization boundary

No offline mutation queue is enabled. Technician evidence and commands require a live authorized session and current server state.

Before enabling queued writes, agree backend idempotency, payload lifetime, authorization/security-version checks, encrypted storage, conflicts, bounded retries and reconciliation. Revoked devices or expired permissions must not submit an action merely because it was queued earlier.

An uncertain result stays uncertain until server state is reloaded.
