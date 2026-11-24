import type { FleetOut, ListParams, Page } from "@rada/contracts";

export interface TenancyGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<FleetOut>>;
  get(tenantId: string, signal?: AbortSignal): Promise<FleetOut>;
}
