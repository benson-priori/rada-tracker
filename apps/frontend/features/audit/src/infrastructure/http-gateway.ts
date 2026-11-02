import type { ApiTransport } from "@rada/api-client";
import { ApiError } from "@rada/api-client";
import { AuditPageOutSchema, operationPath } from "@rada/contracts";

import type { AuditGateway } from "../application/ports/gateway";
import { auditActionFilter } from "../domain/models";

export function createAuditGateway(http: ApiTransport): AuditGateway {
  return {
    async list(params = {}, signal) {
      const typed = params.q?.trim();
      const what = typed ? auditActionFilter(typed) : null;
      if (typed && !what) {
        throw new ApiError(400, "audit_filter_invalid");
      }
      const page = await http.request(operationPath("audit"), AuditPageOutSchema, {
        query: {
          limit: params.limit ?? 100,
          ...(params.cursor ? { before: params.cursor } : {}),
          ...(what ? { what } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return {
        items: page.items,
        next_cursor: page.before === null ? null : String(page.before),
      };
    },
  };
}
