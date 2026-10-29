import type { Me } from "@rada/contracts";

/** Remount private screens whenever the server reports a different access scope. */
export function nativeScopeKey(actor: Me): string {
  return JSON.stringify([
    actor.user_id,
    actor.tenant_id,
    actor.role,
    actor.permissions,
    actor.memberships,
  ]);
}
