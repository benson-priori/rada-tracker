import type { ApiTransport } from "@rada/api-client";
import { BillingPackageSchema, operationPath, pageQuery, pageSchema } from "@rada/contracts";

import type { BillingGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createBillingGateway(http: ApiTransport): BillingGateway {
  return {
    list: (params, signal) =>
      http.request(operationPath("packages"), pageSchema(BillingPackageSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
