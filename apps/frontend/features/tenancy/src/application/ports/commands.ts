import type { FleetOut } from "@rada/contracts";

/** A fleet is created for an owner user office onboarded first; the owner's membership comes with it. */
export interface CreateFleet {
  kind: FleetOut["kind"];
  name: string;
  ownerUserId: string;
}

export interface UpdateFleet {
  name: string;
  ownerName: string;
  ownerEmail: string | null;
}

export interface FleetCommands {
  create(input: CreateFleet): Promise<FleetOut>;
  /** Behind a fresh step-up on the API: suspending locks every member out and stops the fleet's work. */
  setStatus(tenantId: string, status: FleetOut["status"]): Promise<void>;
  /** Behind a fresh step-up on the API: the fleet name and the owner's name and email, never the owner's phone. */
  update(tenantId: string, input: UpdateFleet): Promise<FleetOut>;
}
