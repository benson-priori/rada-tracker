import type { Me } from "@rada/contracts";

export interface ActorContext {
  actor: Me;
  tenantId: string | null;
  activeRole: string | null;
  vehicleScope: readonly string[] | null;
  permissions: ReadonlySet<string>;
}

export function actorContext(actor: Me, tenantId: string | null = actor.tenant_id): ActorContext {
  const membership = actor.memberships.find((item) => item.tenant_id === tenantId);

  return {
    actor,
    tenantId,
    activeRole: membership?.role ?? actor.role,
    vehicleScope: membership?.vehicle_scope ?? null,
    permissions: new Set(actor.permissions),
  };
}
