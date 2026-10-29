import type { ApiTransport } from "@rada/api-client";
import { AlertsOutSchema, operationPath, pageQuery } from "@rada/contracts";

import type { AlertsGateway } from "../application/ports/gateway";

/** The API applies the tenant/vehicle scope and keyset cursor in its procedure. */
export function createAlertsGateway(http: ApiTransport): AlertsGateway {
  return {
    list: (params, signal) =>
      http.request(operationPath("alerts"), AlertsOutSchema, {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
