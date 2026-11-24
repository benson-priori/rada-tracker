import type { ApiTransport } from "@rada/api-client";
import { HesabuOutSchema, numberedPage, operationPath } from "@rada/contracts";

import type { PaymentsGateway } from "../application/ports/gateway";

/** One operating day for the member's permitted vehicles, one page at a time; the current day unless asked. */
export function createPaymentsGateway(http: ApiTransport): PaymentsGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("hesabu"), HesabuOutSchema, {
        query: {
          limit,
          ...(params.offset ? { offset: params.offset } : {}),
          ...(params.q ? { q: params.q } : {}),
          ...(params.day ? { day: params.day } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return { ...numberedPage(response.items, response.total), day: response.day };
    },
  };
}
