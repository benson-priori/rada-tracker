import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  QuarantineClearInSchema,
  type StockIn,
  StockInSchema,
  TrackerAssignInSchema,
  TrackerOutSchema,
} from "@rada/contracts";
import { z } from "zod";

/** The API checks `inventory_edit`, and a step-up for clearing quarantine, on every call. */
export function createDeviceCommands(http: ApiTransport) {
  return {
    addToStock: (input: StockIn) =>
      http.request(operationPath("stockAdd"), TrackerOutSchema, {
        method: "POST",
        body: StockInSchema.parse(input),
      }),
    assignToFleet: (imei: string, tenantId: string) =>
      http.request(operationPath("deviceAssign", { imei }), TrackerOutSchema, {
        method: "POST",
        body: TrackerAssignInSchema.parse({ tenant_id: tenantId }),
      }),
    markCommissioned: (imei: string) =>
      http.request(operationPath("deviceCommissioned", { imei }), z.undefined(), {
        method: "POST",
        body: {},
      }),
    clearQuarantine: (imei: string, acceptIccid: boolean, expectedIccid: string | null) =>
      http.request(operationPath("quarantineClear", { imei }), z.undefined(), {
        method: "POST",
        body: QuarantineClearInSchema.parse({
          accept_iccid: acceptIccid,
          expected_iccid: expectedIccid,
        }),
      }),
  };
}

export type DeviceCommands = ReturnType<typeof createDeviceCommands>;
