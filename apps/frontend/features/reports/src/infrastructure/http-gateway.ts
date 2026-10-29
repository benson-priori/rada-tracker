import type { ApiTransport } from "@rada/api-client";
import {
  boundedPage,
  FleetDaysOutSchema,
  operationPath,
  VehicleDaysOutSchema,
} from "@rada/contracts";

import type { ReportsGateway } from "../application/ports/gateway";

export function createReportsGateway(http: ApiTransport): ReportsGateway {
  return {
    async list(params = {}, signal) {
      const response = await http.request(operationPath("reports"), FleetDaysOutSchema, {
        query: { days: params.days ?? 7, ...(params.to ? { to: params.to } : {}) },
        ...(signal ? { signal } : {}),
      });

      return boundedPage(
        [...response.items].sort((left, right) => left.day.localeCompare(right.day)),
        params.days ?? 7,
      );
    },
    vehicles: (params, signal) =>
      http.request(operationPath("vehicleDays"), VehicleDaysOutSchema, {
        query: {
          to: params.to,
          days: params.days,
          limit: 25,
          ...(params.afterPlate ? { after_plate: params.afterPlate } : {}),
        },
        ...(signal ? { signal } : {}),
      }),
  };
}
