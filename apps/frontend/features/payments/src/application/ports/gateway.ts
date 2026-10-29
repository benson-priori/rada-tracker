import type { ListParams, Page, PaymentsHesabu } from "@rada/contracts";

export interface PaymentsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<PaymentsHesabu>>;
}
