import type { ListParams, Page, VehicleOut } from "@rada/contracts";

export interface FleetGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<VehicleOut>>;
}
