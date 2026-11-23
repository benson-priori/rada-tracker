import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  PendingCountOutSchema,
  type PendingPhoneOut,
  type PendingPhonesOut,
  PendingPhonesOutSchema,
  type PhoneApprovedOut,
  PhoneApprovedOutSchema,
  PhoneDecisionInSchema,
  type PhoneDeclinedOut,
  PhoneDeclinedOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { PhoneApprovals } from "../application/ports/phones";

const Uuid = z.string().uuid();

export type { PendingPhoneOut, PendingPhonesOut, PhoneApprovedOut, PhoneDeclinedOut };

export function createPhoneApprovals(http: ApiTransport): PhoneApprovals {
  const decision = (userId: string) => ({
    method: "POST" as const,
    body: PhoneDecisionInSchema.parse({ user_id: Uuid.parse(userId) }),
  });

  return {
    pending: (signal?: AbortSignal) =>
      http.request(
        operationPath("pendingPhones"),
        PendingPhonesOutSchema,
        signal ? { signal } : {},
      ),
    pendingCount: async (signal?: AbortSignal) =>
      (
        await http.request(
          operationPath("pendingPhoneCount"),
          PendingCountOutSchema,
          signal ? { signal } : {},
        )
      ).total,
    approve: (userId: string, deviceId: string) =>
      http.request(
        operationPath("phoneApprove", { deviceId: Uuid.parse(deviceId) }),
        PhoneApprovedOutSchema,
        decision(userId),
      ),
    decline: (userId: string, deviceId: string) =>
      http.request(
        operationPath("phoneDecline", { deviceId: Uuid.parse(deviceId) }),
        PhoneDeclinedOutSchema,
        decision(userId),
      ),
  };
}
