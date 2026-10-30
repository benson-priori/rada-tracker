import type { ApiTransport } from "@rada/api-client";
import {
  FleetCreateInSchema,
  FleetOutSchema,
  FleetStatusInSchema,
  operationPath,
} from "@rada/contracts";
import { z } from "zod";

import type { FleetCommands } from "../application/ports/commands";

const FleetInput = z
  .object({
    kind: FleetCreateInSchema.shape.kind,
    name: z.string().trim().min(1).max(120),
    ownerUserId: z.string().uuid(),
  })
  .strict();

export function createFleetCommands(http: ApiTransport): FleetCommands {
  return {
    create: (raw) => {
      const input = FleetInput.parse(raw);

      return http.request(operationPath("createCustomer"), FleetOutSchema, {
        method: "POST",
        body: FleetCreateInSchema.parse({
          kind: input.kind,
          name: input.name,
          owner_user_id: input.ownerUserId,
        }),
      });
    },
    setStatus: (tenantId, status) =>
      http.request(
        operationPath("customerStatus", { tenantId: z.string().uuid().parse(tenantId) }),
        z.undefined(),
        {
          method: "POST",
          body: FleetStatusInSchema.parse({ status }),
        },
      ),
  };
}
