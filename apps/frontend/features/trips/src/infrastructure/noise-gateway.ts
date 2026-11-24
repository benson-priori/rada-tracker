import type { ApiTransport } from "@rada/api-client";
import {
  LayersOutSchema,
  NoiseRunsOutSchema,
  operationPath,
  PlatformVisibilityInSchema,
  VisibilityInSchema,
  VisibilityOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { FleetNoiseGateway, OfficeNoiseGateway } from "../application/ports/noise";

/** The fleet comes from the session, so nothing here names one. */
export function createFleetNoiseGateway(http: ApiTransport): FleetNoiseGateway {
  return {
    visibility: (signal) =>
      http.request(operationPath("noiseVisibility"), VisibilityOutSchema, signal ? { signal } : {}),
    setVisibility: (kind, shown) =>
      http.request(operationPath("noiseVisibilitySet"), VisibilityOutSchema, {
        method: "PUT",
        body: VisibilityInSchema.parse({ kind, shown }),
      }),
    runs: (vehicleId, day, signal) =>
      http.request(operationPath("noiseRuns"), NoiseRunsOutSchema, {
        query: { vehicle_id: z.string().uuid().parse(vehicleId), day: z.iso.date().parse(day) },
        ...(signal ? { signal } : {}),
      }),
  };
}

/** The API checks `platform_settings` on every call. */
export function createOfficeNoiseGateway(http: ApiTransport): OfficeNoiseGateway {
  return {
    platform: (signal) =>
      http.request(operationPath("noisePlatform"), LayersOutSchema, signal ? { signal } : {}),
    setPlatform: (kind, shown) =>
      http.request(operationPath("noisePlatformSet"), LayersOutSchema, {
        method: "PATCH",
        body: PlatformVisibilityInSchema.parse({ kind, shown }),
      }),
    fleet: (tenantId, signal) =>
      http.request(
        operationPath("noiseFleet", { tenantId }),
        LayersOutSchema,
        signal ? { signal } : {},
      ),
    setFleet: (tenantId, kind, shown) =>
      http.request(operationPath("noiseFleetSet", { tenantId }), LayersOutSchema, {
        method: "PATCH",
        body: VisibilityInSchema.parse({ kind, shown }),
      }),
  };
}
