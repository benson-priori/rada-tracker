import type { ApiTransport } from "@rada/api-client";
import {
  boundedPage,
  FirstDaysOutSchema,
  FleetDaysOutSchema,
  operationPath,
  tripExportFilename,
  tripExportQuery,
  VehicleDaysOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { ReportsGateway } from "../application/ports/gateway";

export function createReportsGateway(http: ApiTransport): ReportsGateway {
  return {
    firstDays: (signal) =>
      http.request(operationPath("firstDays"), FirstDaysOutSchema, signal ? { signal } : {}),
    async exportTrips(params, signal) {
      const query = tripExportQuery(params.to, params.days);
      const csv = await http.request(operationPath("tripExport"), z.string(), {
        query,
        responseType: "csv",
        ...(signal ? { signal } : {}),
      });

      return { csv, filename: tripExportFilename(query.to, query.days) };
    },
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
          limit: params.limit ?? 25,
          ...(params.afterPlate ? { after_plate: params.afterPlate } : {}),
        },
        ...(signal ? { signal } : {}),
      }),
  };
}
