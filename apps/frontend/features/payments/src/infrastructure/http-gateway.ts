import type { ApiTransport } from "@rada/api-client";
import { HesabuOutSchema, operationPath } from "@rada/contracts";

import type { PaymentsGateway } from "../application/ports/gateway";

/** The whole current operating day for the member's permitted vehicles; the API does not page it. */
export function createPaymentsGateway(http: ApiTransport): PaymentsGateway {
  return {
    async list(_params, signal) {
      const response = await http.request(
        operationPath("hesabu"),
        HesabuOutSchema,
        signal ? { signal } : {},
      );

      return { items: response.items, next_cursor: null, day: response.day };
    },
  };
}
