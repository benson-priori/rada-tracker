import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import { MapOutSchema, PositionsOutSchema, ZonesOutSchema } from "@rada/contracts";

export function createFleetPositionsGateway(http: ApiTransport) {
  return {
    latest: (signal?: AbortSignal) =>
      http.request(operationPath("positions"), PositionsOutSchema, signal ? { signal } : {}),
    zones: (signal?: AbortSignal) =>
      http.request(operationPath("zones"), ZonesOutSchema, signal ? { signal } : {}),
    mapStyle: (signal?: AbortSignal) =>
      http.request(operationPath("liveMap"), MapOutSchema, signal ? { signal } : {}),
  };
}
