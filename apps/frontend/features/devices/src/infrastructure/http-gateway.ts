import type { ApiTransport } from "@rada/api-client";
import {
  CommandsOutSchema,
  numberedPage,
  operationPath,
  RejectedListOutSchema,
  TrackerOutSchema,
  TrackersOutSchema,
} from "@rada/contracts";

import type { DevicesGateway } from "../application/ports/gateway";

export function createDevicesGateway(http: ApiTransport): DevicesGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("devices"), TrackersOutSchema, {
        query: {
          limit,
          ...(params.offset ? { offset: params.offset } : {}),
          ...(params.q ? { q: params.q } : {}),
          ...(params.status ? { status: params.status } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return numberedPage(response.items, response.total);
    },
    rejected: (signal) =>
      http.request(
        operationPath("rejectedDevices"),
        RejectedListOutSchema,
        signal ? { signal } : {},
      ),
    commands: (imei, signal) =>
      http.request(operationPath("deviceCommands", { imei }), CommandsOutSchema, {
        query: { limit: 50 },
        ...(signal ? { signal } : {}),
      }),
    get: (imei, signal) =>
      http.request(operationPath("device", { imei }), TrackerOutSchema, signal ? { signal } : {}),
  };
}
