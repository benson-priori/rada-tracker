import { operationPath } from "@rada/contracts";
import { z } from "zod";
import { AlertsAlertSchema } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
export function createAlertCommands(http: ApiTransport) {
  return {
    acknowledge: (id: string) => http.request(operationPath("acknowledgeAlert", {
      alertId: z.string().uuid().parse(id)
    }), AlertsAlertSchema, {
      method: "POST"
    })
  };
}
