import type { ApiTransport } from "@rada/api-client";
import { InstallJobSchema, operationPath, pageQuery, pageSchema } from "@rada/contracts";

import type { InstallGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createInstallGateway(http: ApiTransport): InstallGateway {
  return {
    list: (params, signal) =>
      http.request(operationPath("jobs"), pageSchema(InstallJobSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
