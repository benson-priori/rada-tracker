import type { AuditEvent, Page, ListParams } from "@rada/contracts";
export interface AuditGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<AuditEvent>>;
}
