import { FleetVehicleSchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { FleetGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createFleetGateway(http: ApiTransport): FleetGateway {
  return {
    list: (params, signal) => http.request(operationPath("vehicles"), pageSchema(FleetVehicleSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
