import type { ApiTransport } from "@rada/api-client";
import {
  numberedPage,
  operationPath,
  StaffVehiclesOutSchema,
  VehicleReassignedOutSchema,
  VehicleReassignInSchema,
} from "@rada/contracts";
import { z } from "zod";

import type {
  StaffVehicleCommands,
  StaffVehiclesGateway,
} from "../application/ports/staff-vehicles";

export function createStaffVehiclesGateway(http: ApiTransport): StaffVehiclesGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("staffVehicles"), StaffVehiclesOutSchema, {
        query: {
          limit,
          ...(params.offset ? { offset: params.offset } : {}),
          ...(params.q ? { q: params.q } : {}),
          ...(params.status ? { status: params.status } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return numberedPage(response.items, response.total);
    },
  };
}

export function createStaffVehicleCommands(http: ApiTransport): StaffVehicleCommands {
  return {
    reassign: (vehicleId, toTenantId, reason) =>
      http.request(
        operationPath("vehicleReassign", { vehicleId: z.string().uuid().parse(vehicleId) }),
        VehicleReassignedOutSchema,
        {
          method: "POST",
          body: VehicleReassignInSchema.parse({ to_tenant: toTenantId, reason: reason.trim() }),
        },
      ),
  };
}
