import type { HesabuRowOut, ListParams, Page } from "@rada/contracts";

/** One operating day's hesabu; `day` is the day the server chose when none was asked for. */
export interface HesabuPage extends Page<HesabuRowOut> {
  day: string;
}

export interface PaymentsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<HesabuPage>;
}
