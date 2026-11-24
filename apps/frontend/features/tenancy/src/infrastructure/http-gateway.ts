import type { ApiTransport } from "@rada/api-client";
import { FleetOutSchema, FleetsOutSchema, numberedPage, operationPath } from "@rada/contracts";
import { z } from "zod";

import type { TenancyGateway } from "../application/ports/gateway";

export function createTenancyGateway(http: ApiTransport): TenancyGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("customers"), FleetsOutSchema, {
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
    get: (tenantId, signal) =>
      http.request(
        operationPath("customer", { tenantId: z.string().uuid().parse(tenantId) }),
        FleetOutSchema,
        signal ? { signal } : {},
      ),
  };
}
