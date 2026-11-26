import type { ApiTransport } from "@rada/api-client";
import { FleetStatusSchema, MapLayersSchema, operationPath } from "@rada/contracts";

/** Where every vehicle in the member's scope is now, and the fleet's published zones and route checkpoints. */
export function createLiveFleetGateway(http: ApiTransport) {
  return {
    status: (signal?: AbortSignal) =>
      http.request(operationPath("liveStatus"), FleetStatusSchema, signal ? { signal } : {}),
    layers: (signal?: AbortSignal) =>
      http.request(operationPath("liveLayers"), MapLayersSchema, signal ? { signal } : {}),
  };
}

export type LiveFleetGateway = ReturnType<typeof createLiveFleetGateway>;
