import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  TrackerInSchema,
  type VehicleCreateIn,
  VehicleCreateInSchema,
  VehicleOutSchema,
  type VehicleStatusIn,
  VehicleStatusInSchema,
  type VehicleUpdateIn,
  VehicleUpdateInSchema,
} from "@rada/contracts";
import { z } from "zod";

/** The API checks `vehicles_edit` on every call, and a step-up on linking or unlinking a tracker. The plate is sent
 * as typed; the API returns it in its canonical form. */
export function createVehicleEditor(http: ApiTransport) {
  const get = (vehicleId: string) =>
    http.request(operationPath("vehicle", { vehicleId }), VehicleOutSchema);

  return {
    get,
    create: (input: VehicleCreateIn) =>
      http.request(operationPath("vehicleCreate"), VehicleOutSchema, {
        method: "POST",
        body: VehicleCreateInSchema.parse(input),
      }),
    update: (vehicleId: string, changes: VehicleUpdateIn) =>
      http.request(operationPath("vehicleUpdate", { vehicleId }), VehicleOutSchema, {
        method: "PATCH",
        body: VehicleUpdateInSchema.parse(changes),
      }),
    setStatus: async (vehicleId: string, status: VehicleStatusIn["status"]) => {
      await http.request(operationPath("vehicleStatus", { vehicleId }), z.undefined(), {
        method: "POST",
        body: VehicleStatusInSchema.parse({ status }),
      });

      return get(vehicleId);
    },
    linkTracker: (vehicleId: string, imei: string) =>
      http.request(operationPath("vehicleTrackerLink", { vehicleId }), VehicleOutSchema, {
        method: "PUT",
        body: TrackerInSchema.parse({ imei }),
      }),
    unlinkTracker: async (vehicleId: string) => {
      await http.request(operationPath("vehicleTrackerUnlink", { vehicleId }), z.undefined(), {
        method: "DELETE",
      });

      return get(vehicleId);
    },
  };
}

export type VehicleEditor = ReturnType<typeof createVehicleEditor>;
