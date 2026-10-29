import type { ApiTransport } from "@rada/api-client";
import { boundedPage, FleetsOutSchema, operationPath } from "@rada/contracts";

import type { TenancyGateway } from "../application/ports/gateway";

export function createTenancyGateway(http: ApiTransport): TenancyGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("customers"), FleetsOutSchema, {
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
