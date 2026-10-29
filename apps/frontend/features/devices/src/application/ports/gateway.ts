import type { DevicesDevice, Page, ListParams } from "@rada/contracts";
export interface DevicesGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<DevicesDevice>>;
}
