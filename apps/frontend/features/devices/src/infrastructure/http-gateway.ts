import { DevicesDeviceSchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { DevicesGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createDevicesGateway(http: ApiTransport): DevicesGateway {
  return {
    list: (params, signal) => http.request(operationPath("devices"), pageSchema(DevicesDeviceSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
