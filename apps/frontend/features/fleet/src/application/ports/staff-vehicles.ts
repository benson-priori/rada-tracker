import type { ListParams, Page, StaffVehicleOut, VehicleReassignedOut } from "@rada/contracts";

export interface StaffVehiclesGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<StaffVehicleOut>>;
}

export interface StaffVehicleCommands {
  /** Super admins only, behind a fresh step-up on the API: the vehicle and its tracker join another fleet. */
  reassign(vehicleId: string, toTenantId: string, reason: string): Promise<VehicleReassignedOut>;
}
