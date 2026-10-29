import { ReportsFleetDaySchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { ReportsGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createReportsGateway(http: ApiTransport): ReportsGateway {
  return {
    list: (params, signal) => http.request(operationPath("reports"), pageSchema(ReportsFleetDaySchema), {
      query: pageQuery({
        ...params,
        limit: params?.limit ?? params?.days ?? 50
      }),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
