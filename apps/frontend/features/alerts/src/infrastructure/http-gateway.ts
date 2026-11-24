import type { ApiTransport } from "@rada/api-client";
import { AlertOutSchema, AlertsOutSchema, operationPath, pageQuery } from "@rada/contracts";
import { z } from "zod";

import type { AlertsGateway } from "../application/ports/gateway";

/** The API applies the tenant/vehicle scope, the member's alert switches and the keyset cursor in its procedure. */
export function createAlertsGateway(http: ApiTransport): AlertsGateway {
  return {
    list: (params, signal, filter = {}) =>
      http.request(operationPath("alerts"), AlertsOutSchema, {
        query: {
          ...pageQuery(params),
          ...(filter.status ? { status: filter.status } : {}),
          ...(filter.kind ? { kind: z.string().min(1).max(64).parse(filter.kind) } : {}),
          ...(filter.vehicleId ? { vehicle: z.guid().parse(filter.vehicleId) } : {}),
        },
        ...(signal ? { signal } : {}),
      }),
    get: (alertId, signal) =>
      http.request(
        operationPath("alert", { alertId: z.guid().parse(alertId) }),
        AlertOutSchema,
        signal ? { signal } : {},
      ),
  };
}
