import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  ThresholdsHistoryOutSchema,
  ThresholdsInSchema,
  ThresholdsSetOutSchema,
} from "@rada/contracts";

import type { EngineThresholdsGateway } from "../application/ports/thresholds";

/** The API checks `engine_thresholds` on every call and asks for step-up on a change. */
export function createEngineThresholdsGateway(http: ApiTransport): EngineThresholdsGateway {
  return {
    list: (before, signal) =>
      http.request(operationPath("engineThresholds"), ThresholdsHistoryOutSchema, {
        ...(before === null ? {} : { query: { before } }),
        ...(signal ? { signal } : {}),
      }),
    set: (expectedVersion, changes, note) =>
      http.request(operationPath("engineThresholdsSet"), ThresholdsSetOutSchema, {
        method: "PATCH",
        body: ThresholdsInSchema.parse({
          expected_version: expectedVersion,
          changes,
          ...(note ? { note } : {}),
        }),
      }),
  };
}
