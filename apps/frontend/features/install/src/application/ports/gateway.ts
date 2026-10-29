import type { InstallJob, Page, ListParams } from "@rada/contracts";
export interface InstallGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<InstallJob>>;
}
