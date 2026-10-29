import type { AuditEvent, ListParams, Page } from "@rada/contracts";

export interface AuditGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<AuditEvent>>;
}
