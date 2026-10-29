import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import {
  FleetVehiclePositionSchema,
  FleetZoneSchema,
  type ListParams,
  pageQuery,
  pageSchema,
} from "@rada/contracts";

export function createFleetPositionsGateway(http: ApiTransport) {
  return {
    latest: (signal?: AbortSignal) =>
      http.request(operationPath("positions"), pageSchema(FleetVehiclePositionSchema), {
        query: {
          limit: 100,
        },
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
    zones: (params: ListParams = {}, signal?: AbortSignal) =>
      http.request(operationPath("zones"), pageSchema(FleetZoneSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
