import { operationPath } from "@rada/contracts";
import { FleetVehiclePositionSchema, pageSchema } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
export function createTelemetryGateway(http: ApiTransport) {
  return {
    latest: (signal?: AbortSignal) => http.request(operationPath("telemetry"), pageSchema(FleetVehiclePositionSchema), {
      query: {
        limit: 100
      },
      ...(signal ? {
        signal
      } : {})
    })
  };
}
