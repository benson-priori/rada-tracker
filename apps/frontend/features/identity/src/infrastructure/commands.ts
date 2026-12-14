import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  PasswordLinkSentOutSchema,
  StaffAlertPhoneInSchema,
  StaffRoleInSchema,
  UserCreateInSchema,
  UserOutSchema,
  UserRoleGrantInSchema,
  UserStatusInSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { UserCommands } from "../application/ports/commands";

const OwnerInput = z
  .object({
    name: z.string().trim().min(1).max(80),
    phone: z.string().trim().min(9).max(20),
    email: z.string().trim().toLowerCase().max(254).nullable(),
  })
  .strict();

export function createUserCommands(http: ApiTransport): UserCommands {
  return {
    createOwner: (raw) => {
      const input = OwnerInput.parse(raw);

      return http.request(operationPath("createUser"), UserOutSchema, {
        method: "POST",
        body: UserCreateInSchema.parse({
          kind: "owner_user",
          name: input.name,
          phone: input.phone,
          email: input.email || null,
        }),
      });
    },
    createStaff: (input) =>
      http.request(operationPath("createUser"), UserOutSchema, {
        method: "POST",
        body: UserCreateInSchema.parse({
          kind: "staff",
          name: input.name.trim(),
          phone: input.phone?.trim() || null,
          email: input.email.trim().toLowerCase(),
          role: input.role,
        }),
      }),
    setStaffRole: (userId, role) =>
      http.request(
        operationPath("staffRole", { userId: z.string().uuid().parse(userId) }),
        z.undefined(),
        { method: "PUT", body: StaffRoleInSchema.parse({ role }) },
      ),
    grantOwnerAccess: (userId) =>
      http.request(
        operationPath("userRoleGrant", { userId: z.string().uuid().parse(userId) }),
        z.undefined(),
        { method: "POST", body: UserRoleGrantInSchema.parse({ kind: "owner_user", role: null }) },
      ),
    setStaffAlertPhone: (userId, phone) =>
      http.request(
        operationPath("staffAlertPhone", { userId: z.string().uuid().parse(userId) }),
        z.undefined(),
        { method: "PUT", body: StaffAlertPhoneInSchema.parse({ phone: phone.trim() }) },
      ),
    sendStaffPasswordLink: (userId) =>
      http.request(
        operationPath("staffPasswordLink", { userId: z.string().uuid().parse(userId) }),
        PasswordLinkSentOutSchema,
        { method: "POST" },
      ),
    setStatus: (userId, status) =>
      http.request(
        operationPath("userStatus", { userId: z.string().uuid().parse(userId) }),
        z.undefined(),
        {
          method: "POST",
          body: UserStatusInSchema.parse({ status }),
        },
      ),
  };
}
