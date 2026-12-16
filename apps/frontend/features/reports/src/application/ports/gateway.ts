import type { FirstDaysOut, FleetDayOut, ListParams, Page, VehicleDaysOut } from "@rada/contracts";

export interface ReportsGateway {
  firstDays(signal?: AbortSignal): Promise<FirstDaysOut>;
  exportTrips(
    params: { to: string; days: number },
    signal?: AbortSignal,
  ): Promise<{ csv: string; filename: string }>;
  vehicles(
    params: { to: string; days: number; limit?: number; afterPlate?: string },
    signal?: AbortSignal,
  ): Promise<VehicleDaysOut>;
  list(params?: ListParams & { to?: string }, signal?: AbortSignal): Promise<Page<FleetDayOut>>;
}
