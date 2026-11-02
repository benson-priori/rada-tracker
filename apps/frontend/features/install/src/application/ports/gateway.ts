import type { ListParams, Page } from "@rada/contracts";

import type { InstallJob } from "../../domain/models";

export interface InstallGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<InstallJob>>;
}
