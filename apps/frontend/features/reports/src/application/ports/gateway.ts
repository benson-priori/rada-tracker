import type { FleetDayOut, ListParams, Page, VehicleDaysOut } from "@rada/contracts";

export interface ReportsGateway {
  vehicles(
    params: { to: string; days: number; afterPlate?: string },
    signal?: AbortSignal,
  ): Promise<VehicleDaysOut>;
  list(params?: ListParams & { to?: string }, signal?: AbortSignal): Promise<Page<FleetDayOut>>;
}
