import type { AlertOut, ListParams, Page } from "@rada/contracts";

export interface AlertFilter {
  status?: AlertOut["status"];
  kind?: string;
  vehicleId?: string;
}

export interface AlertsGateway {
  list(params?: ListParams, signal?: AbortSignal, filter?: AlertFilter): Promise<Page<AlertOut>>;
  get(alertId: string, signal?: AbortSignal): Promise<AlertOut>;
}
