import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  UserCreateInSchema,
  UserOutSchema,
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
