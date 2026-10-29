import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import { z } from "zod";

export function createSupportGateway(http: ApiTransport) {
  return {
    grant: () =>
      http.request(
        operationPath("supportGrant"),
        z.object({
          grant_id: z.string().uuid(),
          until: z.string().datetime({
            offset: true,
          }),
        }),
        {
          method: "POST",
        },
      ),
    endGrant: () =>
      http.request(operationPath("endSupportGrant"), z.undefined(), {
        method: "DELETE",
      }),
  };
}
