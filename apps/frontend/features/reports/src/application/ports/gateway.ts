import type { ReportsFleetDay, Page, ListParams } from "@rada/contracts";
export interface ReportsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<ReportsFleetDay>>;
}
