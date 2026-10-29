import type { FleetVehicle, Page, ListParams } from "@rada/contracts";
export interface FleetGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<FleetVehicle>>;
}
