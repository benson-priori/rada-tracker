import type { ApiTransport } from "@rada/api-client";
import { boundedPage, operationPath, VehiclesOutSchema } from "@rada/contracts";

import type { FleetGateway } from "../application/ports/gateway";

export function createFleetGateway(http: ApiTransport): FleetGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("vehicles"), VehiclesOutSchema, {
        query: {
          limit,
          ...(params.q ? { q: params.q } : {}),
          ...(params.status ? { status: params.status } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return boundedPage(response.items, limit);
    },
  };
}
