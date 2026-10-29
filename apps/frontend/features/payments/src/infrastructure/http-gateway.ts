import type { ApiTransport } from "@rada/api-client";
import { operationPath, pageQuery, pageSchema, PaymentsHesabuSchema } from "@rada/contracts";

import type { PaymentsGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createPaymentsGateway(http: ApiTransport): PaymentsGateway {
  return {
    list: (params, signal) =>
      http.request(operationPath("hesabu"), pageSchema(PaymentsHesabuSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
