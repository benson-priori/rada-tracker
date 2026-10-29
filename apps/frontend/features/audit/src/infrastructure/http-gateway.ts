import type { ApiTransport } from "@rada/api-client";
import { AuditEventSchema, operationPath, pageQuery, pageSchema } from "@rada/contracts";

import type { AuditGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createAuditGateway(http: ApiTransport): AuditGateway {
  return {
    list: (params, signal) =>
      http.request(operationPath("audit"), pageSchema(AuditEventSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
  };
}
