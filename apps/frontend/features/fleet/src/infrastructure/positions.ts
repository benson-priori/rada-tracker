import { operationPath } from "@rada/contracts";
import { FleetVehiclePositionSchema, FleetZoneSchema, pageSchema, pageQuery, type ListParams } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
export function createFleetPositionsGateway(http: ApiTransport) {
  return {
    latest: (signal?: AbortSignal) => http.request(operationPath("positions"), pageSchema(FleetVehiclePositionSchema), {
      query: {
        limit: 100
      },
      ...(signal ? {
        signal
      } : {})
    }),
    zones: (params: ListParams = {}, signal?: AbortSignal) => http.request(operationPath("zones"), pageSchema(FleetZoneSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
