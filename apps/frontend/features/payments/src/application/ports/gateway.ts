import type { HesabuRowOut, ListParams, Page } from "@rada/contracts";

/** One operating day's hesabu; `day` is the day the server chose when none was asked for. */
export interface HesabuPage extends Page<HesabuRowOut> {
  day: string;
}

/** `day` asks for that operating day; without it the server answers with the current one. */
export type HesabuParams = ListParams & { day?: string };

export interface PaymentsGateway {
  list(params?: HesabuParams, signal?: AbortSignal): Promise<HesabuPage>;
}
