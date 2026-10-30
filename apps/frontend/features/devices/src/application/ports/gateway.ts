import type { CommandsOut, ListParams, Page, RejectedListOut, TrackerOut } from "@rada/contracts";

export interface DevicesGateway {
  rejected(signal?: AbortSignal): Promise<RejectedListOut>;
  commands(imei: string, signal?: AbortSignal): Promise<CommandsOut>;
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<TrackerOut>>;
  get(imei: string, signal?: AbortSignal): Promise<TrackerOut>;
}
