import type { Customer, Page, ListParams } from "@rada/contracts";
export interface TenancyGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<Customer>>;
}
