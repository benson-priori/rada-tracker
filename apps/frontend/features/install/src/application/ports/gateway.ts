import type { InstallJob, ListParams, Page } from "@rada/contracts";

export interface InstallGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<InstallJob>>;
}
