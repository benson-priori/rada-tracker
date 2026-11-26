import type { ListParams, Page } from "@rada/contracts";

import type { InstallJob } from "../../domain/models";

/** `from` and `to` bound `scheduled_for`: from inclusive, to exclusive, ISO datetimes with an offset. */
export type InstallJobsQuery = ListParams & {
  from?: string;
  to?: string;
};

export interface InstallGateway {
  list(params?: InstallJobsQuery, signal?: AbortSignal): Promise<Page<InstallJob>>;
}
