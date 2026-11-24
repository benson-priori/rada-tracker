import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import { FleetVehiclePositionSchema, pageSchema } from "@rada/contracts";

export function createTelemetryGateway(http: ApiTransport) {
  return {
    latest: (signal?: AbortSignal) =>
      http.request(operationPath("telemetry"), pageSchema(FleetVehiclePositionSchema), {
        query: {
          limit: 100,
        },
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
