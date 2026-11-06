import type { ApiTransport } from "@rada/api-client";
import { HesabuOutSchema, numberedPage, operationPath } from "@rada/contracts";

import type { PaymentsGateway } from "../application/ports/gateway";

/** The current operating day for the member's permitted vehicles, one page at a time. */
export function createPaymentsGateway(http: ApiTransport): PaymentsGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("hesabu"), HesabuOutSchema, {
        query: {
          limit,
          ...(params.offset ? { offset: params.offset } : {}),
          ...(params.q ? { q: params.q } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return { ...numberedPage(response.items, response.total), day: response.day };
    },
  };
}
