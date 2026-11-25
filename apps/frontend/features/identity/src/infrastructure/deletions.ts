import type { ApiTransport } from "@rada/api-client";
import {
  type DeletionCursor,
  DeletionCursorSchema,
  DeletionDecisionInSchema,
  DeletionDecisionOutSchema,
  DeletionQueueSchema,
  operationPath,
} from "@rada/contracts";
import { z } from "zod";

import type { DeletionQueueGateway } from "../application/ports/deletions";

const Uuid = z.string().uuid();

export function createDeletionQueue(http: ApiTransport): DeletionQueueGateway {
  return {
    list: (after: DeletionCursor | null, signal?: AbortSignal) => {
      const cursor = after === null ? null : DeletionCursorSchema.parse(after);

      return http.request(operationPath("deletionRequests"), DeletionQueueSchema, {
        ...(cursor
          ? { query: { after_requested_at: cursor.requested_at, after_id: cursor.id } }
          : {}),
        ...(signal ? { signal } : {}),
      });
    },
    complete: (requestId: string) =>
      http.request(
        operationPath("deletionRequestComplete", { requestId: Uuid.parse(requestId) }),
        DeletionDecisionOutSchema,
        { method: "POST" },
      ),
    decline: (requestId: string, reason: string) =>
      http.request(
        operationPath("deletionRequestDecline", { requestId: Uuid.parse(requestId) }),
        DeletionDecisionOutSchema,
        { method: "POST", body: DeletionDecisionInSchema.parse({ reason: reason.trim() }) },
      ),
  };
}
