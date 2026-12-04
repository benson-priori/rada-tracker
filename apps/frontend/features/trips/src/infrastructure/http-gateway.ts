import type { ApiTransport } from "@rada/api-client";
import {
  DaySummarySchema,
  LiveTripsOutSchema,
  operationPath,
  RouteNormsOutSchema,
  RulesPreviewDayTripsOutSchema,
  RulesPreviewSummaryOutSchema,
  TripDetailOutSchema,
  TripsOutSchema,
  TripTrackSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { TripsGateway } from "../application/ports/gateway";

/** One operating day, newest first; the API's `before` is the next page's cursor. */
export function createTripsGateway(http: ApiTransport): TripsGateway {
  return {
    async list(day, params = {}, signal) {
      const response = await http.request(operationPath("trips"), TripsOutSchema, {
        query: {
          day: z.iso.date().parse(day),
          limit: params.limit ?? 50,
          ...(params.cursor ? { before: z.string().uuid().parse(params.cursor) } : {}),
          ...(params.vehicleId ? { vehicle_id: z.string().uuid().parse(params.vehicleId) } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return { items: response.items, next_cursor: response.before };
    },
    get: (tripId, signal) =>
      http.request(
        operationPath("trip", { tripId }),
        TripDetailOutSchema,
        signal ? { signal } : {},
      ),
    track: (tripId, signal) =>
      http.request(
        operationPath("tripTrack", { tripId }),
        TripTrackSchema,
        signal ? { signal } : {},
      ),
    daySummary: (day, vehicleId, signal) =>
      http.request(operationPath("daySummary"), DaySummarySchema, {
        query: {
          day: z.iso.date().parse(day),
          ...(vehicleId ? { vehicle_id: z.string().uuid().parse(vehicleId) } : {}),
        },
        ...(signal ? { signal } : {}),
      }),
    live: (signal) =>
      http.request(operationPath("liveTrips"), LiveTripsOutSchema, signal ? { signal } : {}),
    routeNorms: (routeKey, signal) =>
      http.request(
        operationPath("routeNorms", { routeKey }),
        RouteNormsOutSchema,
        signal ? { signal } : {},
      ),
    rulesPreview: (signal) =>
      http.request(
        operationPath("rulesPreview"),
        RulesPreviewSummaryOutSchema,
        signal ? { signal } : {},
      ),
    rulesPreviewDay: (vehicleId, day, signal) =>
      http.request(operationPath("rulesPreviewDay"), RulesPreviewDayTripsOutSchema, {
        query: { vehicle_id: z.string().uuid().parse(vehicleId), day: z.iso.date().parse(day) },
        ...(signal ? { signal } : {}),
      }),
  };
}
