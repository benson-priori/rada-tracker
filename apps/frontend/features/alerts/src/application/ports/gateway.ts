import type { AlertOut, ListParams, Page } from "@rada/contracts";

export interface AlertsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<AlertOut>>;
}
