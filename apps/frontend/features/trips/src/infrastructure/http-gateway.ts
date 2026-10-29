import { TripsTripSchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { TripsGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createTripsGateway(http: ApiTransport): TripsGateway {
  return {
    list: (params, signal) => http.request(operationPath("trips"), pageSchema(TripsTripSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
