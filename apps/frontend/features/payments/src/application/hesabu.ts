import type { ListParams } from "@rada/contracts";

import type { HesabuPage, PaymentsGateway } from "./ports/gateway";

export type HesabuReader = (params: ListParams, signal?: AbortSignal) => Promise<HesabuPage>;

/**
 * Hesabu for one screen. The first page shows the current operating day and every later page asks for that same
 * day, so paging across 03:00 Nairobi never mixes two days' takings or records cash against a day not on screen.
 */
export function createHesabuReader(gateway: PaymentsGateway): HesabuReader {
  let day: string | undefined;

  return async (params, signal) => {
    const page = await gateway.list(params.offset && day ? { ...params, day } : params, signal);
    day = page.day;

    return page;
  };
}
