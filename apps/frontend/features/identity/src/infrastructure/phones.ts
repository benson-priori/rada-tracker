import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  PendingCountOutSchema,
  type PendingPhoneOut,
  type PendingPhonesOut,
  PendingPhonesOutSchema,
  type PhoneApprovedOut,
  PhoneApprovedOutSchema,
  type PhoneAutoApproval,
  type PhoneAutoApprovalItem,
  PhoneAutoApprovalSchema,
  PhoneAutoApprovalsSchema,
  PhoneAutoApproveInSchema,
  PhoneDecisionInSchema,
  type PhoneDeclinedOut,
  PhoneDeclinedOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { PhoneApprovals } from "../application/ports/phones";

const Uuid = z.string().uuid();

export type {
  PendingPhoneOut,
  PendingPhonesOut,
  PhoneApprovedOut,
  PhoneAutoApproval,
  PhoneAutoApprovalItem,
  PhoneDeclinedOut,
};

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
    autoApprovals: (signal?: AbortSignal) =>
      http.request(
        operationPath("phoneAutoApprovals"),
        PhoneAutoApprovalsSchema,
        signal ? { signal } : {},
      ),
    autoApprove: (userId: string, until: string) =>
      http.request(
        operationPath("phoneAutoApprove", { userId: Uuid.parse(userId) }),
        PhoneAutoApprovalSchema,
        { method: "PUT", body: PhoneAutoApproveInSchema.parse({ until }) },
      ),
    stopAutoApprove: (userId: string) =>
      http.request(
        operationPath("phoneAutoApproveClear", { userId: Uuid.parse(userId) }),
        z.undefined(),
        { method: "DELETE" },
      ),
  };
}
