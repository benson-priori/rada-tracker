import type { BillingPackage, ListParams, Page } from "@rada/contracts";

export interface BillingGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<BillingPackage>>;
}
