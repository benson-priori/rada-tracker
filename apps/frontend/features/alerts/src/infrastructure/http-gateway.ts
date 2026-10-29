import { AlertsAlertSchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { AlertsGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createAlertsGateway(http: ApiTransport): AlertsGateway {
  return {
    list: (params, signal) => http.request(operationPath("alerts"), pageSchema(AlertsAlertSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
