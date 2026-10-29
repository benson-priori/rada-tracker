import { CustomerSchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { TenancyGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createTenancyGateway(http: ApiTransport): TenancyGateway {
  return {
    list: (params, signal) => http.request(operationPath("customers"), pageSchema(CustomerSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
