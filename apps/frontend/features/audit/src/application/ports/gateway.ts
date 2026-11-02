import type { AuditEntryOut, ListParams, Page } from "@rada/contracts";

export interface AuditGateway {
  /** Newest first. `q` filters by action, an exact action or a prefix ending in a dot; `cursor` is the id the
   *  previous page answered as `before`. */
  list(this: void, params?: ListParams, signal?: AbortSignal): Promise<Page<AuditEntryOut>>;
}
