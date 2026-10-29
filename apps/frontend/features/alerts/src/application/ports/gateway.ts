import type { AlertsAlert, Page, ListParams } from "@rada/contracts";
export interface AlertsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<AlertsAlert>>;
}
