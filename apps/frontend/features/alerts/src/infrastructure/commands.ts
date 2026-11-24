import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import { AlertOutSchema } from "@rada/contracts";
import { z } from "zod";

export function createAlertCommands(http: ApiTransport) {
  return {
    acknowledge: (id: string) =>
      http.request(
        operationPath("acknowledgeAlert", {
          alertId: z.string().uuid().parse(id),
        }),
        AlertOutSchema,
        {
          method: "POST",
          body: {},
        },
      ),
  };
}
