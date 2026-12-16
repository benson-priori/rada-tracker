import type { ListParams } from "@rada/contracts";

import type { HesabuPage, PaymentsGateway } from "./ports/gateway";

export type HesabuReader = (params: ListParams, signal?: AbortSignal) => Promise<HesabuPage>;

/**
 * Hesabu for one screen: the `chosen` day, or the current operating day when none is. Every later page asks for the
 * first page's day, so paging across 03:00 Nairobi never mixes two days' takings or records cash against a day not
 * on screen.
 */
export function createHesabuReader(gateway: PaymentsGateway, chosen?: string): HesabuReader {
  let day: string | undefined;

  return async (params, signal) => {
    const asked = chosen ?? (params.offset ? day : undefined);
    const page = await gateway.list(asked ? { ...params, day: asked } : params, signal);
    day = page.day;

    return page;
  };
}
