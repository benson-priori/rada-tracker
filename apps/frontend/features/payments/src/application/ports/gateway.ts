import type { PaymentsHesabu, Page, ListParams } from "@rada/contracts";
export interface PaymentsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<PaymentsHesabu>>;
}
