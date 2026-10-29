import type { BillingPackage, Page, ListParams } from "@rada/contracts";
export interface BillingGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<BillingPackage>>;
}
