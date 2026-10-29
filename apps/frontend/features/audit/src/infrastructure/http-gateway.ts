import { AuditEventSchema, pageSchema, pageQuery, operationPath } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { AuditGateway } from "../application/ports/gateway";

/** Proposed HTTP binding; reconcile with completed backend OpenAPI. */
export function createAuditGateway(http: ApiTransport): AuditGateway {
  return {
    list: (params, signal) => http.request(operationPath("audit"), pageSchema(AuditEventSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
