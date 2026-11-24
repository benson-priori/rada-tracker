import { z } from "zod";

/**
 * Owner app tracking reads (lane L1), published ahead of their routes so the screens can be built against them.
 * Once the routes land, the generated `TripTrackOutSchema`, `FleetStatusOutSchema`, `MapLayersOutSchema` and
 * `DaySummaryOutSchema` in generated/api.ts carry the same fields and these become aliases of them.
 * A null is never a zero: it means the figure is not known or not shared, and the screen says so.
 */

const instant = z.string().datetime({ offset: true });
const latitude = z.number().min(-90).max(90);
const longitude = z.number().min(-180).max(180);

/** GET /trips/{trip_id}/track: the trip's own cleaned GPS track, oldest first, never a routed line. */
export const TrackPointSchema = z.object({
  lat: latitude,
  lon: longitude,
  time: instant,
});

export const TripTrackSchema = z.object({
  trip_id: z.string().uuid(),
  completeness: z.enum(["live", "completed", "partial"]),
  started_at: instant,
  ended_at: instant.nullable(),
  /** At most 500 points, simplified to about 10 m. Empty means "No trip data yet". */
  points: z.array(TrackPointSchema).max(500),
  start: TrackPointSchema.nullable(),
  end: TrackPointSchema.nullable(),
  fixes_read: z.number().int().nonnegative(),
  fixes_dropped: z.number().int().nonnegative(),
});

/** GET /live/status: every active vehicle in the member's scope, by plate. */
export const FleetStatusKindSchema = z.enum(["live", "stopped", "offline", "unknown"]);

export const FleetVehicleStatusSchema = z.object({
  vehicle_id: z.string().uuid(),
  plate: z.string(),
  status: FleetStatusKindSchema,
  /** Only for `unknown`: why there is no status to share. */
  unknown_reason: z.enum(["no_tracker", "never_reported", "unverified"]).nullable(),
  /** Null puts the vehicle under "Not on the map"; a spot is never guessed. */
  position: z
    .object({
      lat: latitude,
      lon: longitude,
      heading: z.number().int().min(0).max(360).nullable(),
      speed_kmh: z.number().int().nonnegative().nullable(),
      time: instant,
    })
    .nullable(),
  /** When the vehicle entered this status; null when not known. */
  since: instant.nullable(),
  /** The published zone it is in, else a named learned place, else null. */
  place_name: z.string().nullable(),
});

export const FleetStatusSchema = z.object({
  items: z.array(FleetVehicleStatusSchema),
  counts: z.object({
    live: z.number().int().nonnegative(),
    stopped: z.number().int().nonnegative(),
    offline: z.number().int().nonnegative(),
    unknown: z.number().int().nonnegative(),
  }),
});

/** GET /live/layers: the published zones (main = route end) and the learned routes' checkpoints. */
export const MapZoneSchema = z.object({
  id: z.string().uuid(),
  name: z.string(),
  lat: latitude,
  lon: longitude,
  radius_m: z.number().int().positive(),
  main: z.boolean(),
});

export const MapRouteSchema = z.object({
  id: z.string().uuid(),
  origin_zone_id: z.string().uuid(),
  destination_zone_id: z.string().uuid(),
  checkpoints: z.array(z.object({ lat: latitude, lon: longitude })),
});

export const MapLayersSchema = z.object({
  /** Null, with empty lists, until the fleet first publishes zones. */
  zone_set_version: z.number().int().positive().nullable(),
  zones: z.array(MapZoneSchema),
  routes: z.array(MapRouteSchema),
});

/** GET /reports/day-summary?day=&vehicle_id=: one operating day for the fleet and each vehicle. */
export const MpesaFigureSchema = z.discriminatedUnion("state", [
  z.object({
    state: z.literal("received"),
    received_cents: z.number().int().nonnegative(),
    per_trip_cents: z.number().int().nonnegative().nullable(),
  }),
  z.object({ state: z.literal("not_linked") }),
  z.object({ state: z.literal("hidden") }),
]);

export const DayFiguresSchema = z.object({
  trips_done: z.number().int().nonnegative(),
  trip_distance_m: z.number().int().nonnegative(),
  /** Null when no trip was done. */
  average_trip_s: z.number().int().nonnegative().nullable(),
  mpesa: MpesaFigureSchema,
});

export const VehicleDayFiguresSchema = DayFiguresSchema.extend({
  vehicle_id: z.string().uuid(),
  plate: z.string(),
});

export const DaySummarySchema = z.object({
  day: z.string().date(),
  fleet: DayFiguresSchema,
  vehicles: z.array(VehicleDayFiguresSchema),
});

export type TrackPoint = z.infer<typeof TrackPointSchema>;
export type TripTrack = z.infer<typeof TripTrackSchema>;
export type FleetStatusKind = z.infer<typeof FleetStatusKindSchema>;
export type FleetVehicleStatus = z.infer<typeof FleetVehicleStatusSchema>;
export type FleetStatus = z.infer<typeof FleetStatusSchema>;
export type MapZone = z.infer<typeof MapZoneSchema>;
export type MapRoute = z.infer<typeof MapRouteSchema>;
export type MapLayers = z.infer<typeof MapLayersSchema>;
export type MpesaFigure = z.infer<typeof MpesaFigureSchema>;
export type DayFigures = z.infer<typeof DayFiguresSchema>;
export type VehicleDayFigures = z.infer<typeof VehicleDayFiguresSchema>;
export type DaySummary = z.infer<typeof DaySummarySchema>;

const V1 = "6f1c2a40-0000-4000-8000-000000000001";
const V2 = "6f1c2a40-0000-4000-8000-000000000002";
const V3 = "6f1c2a40-0000-4000-8000-000000000003";
const Z1 = "6f1c2a40-0000-4000-8000-0000000000a1";
const Z2 = "6f1c2a40-0000-4000-8000-0000000000a2";

/** Shape examples for fixtures and tests. The plates and places are invented, so never ship them as data. */
export const ownerTrackExamples = {
  tripTrack: {
    trip_id: "6f1c2a40-0000-4000-8000-0000000000f1",
    completeness: "partial",
    started_at: "2026-11-24T05:40:12+00:00",
    ended_at: "2026-11-24T06:31:50+00:00",
    points: [
      { lat: -1.2833, lon: 36.8167, time: "2026-11-24T05:40:12+00:00" },
      { lat: -1.2712, lon: 36.8379, time: "2026-11-24T05:52:03+00:00" },
      { lat: -1.2205, lon: 36.8877, time: "2026-11-24T06:31:50+00:00" },
    ],
    start: { lat: -1.2833, lon: 36.8167, time: "2026-11-24T05:40:12+00:00" },
    end: { lat: -1.2205, lon: 36.8877, time: "2026-11-24T06:31:50+00:00" },
    fixes_read: 412,
    fixes_dropped: 9,
  },
  fleetStatus: {
    items: [
      {
        vehicle_id: V1,
        plate: "KAA 001A",
        status: "stopped",
        unknown_reason: null,
        position: {
          lat: -1.2205,
          lon: 36.8877,
          heading: 90,
          speed_kmh: 0,
          time: "2026-11-24T08:02:00+00:00",
        },
        since: "2026-11-24T07:48:31+00:00",
        place_name: "Example terminus",
      },
      {
        vehicle_id: V2,
        plate: "KAA 002B",
        status: "offline",
        unknown_reason: null,
        position: {
          lat: -1.3001,
          lon: 36.7802,
          heading: null,
          speed_kmh: null,
          time: "2026-11-23T19:10:00+00:00",
        },
        since: "2026-11-23T19:10:00+00:00",
        place_name: null,
      },
      {
        vehicle_id: V3,
        plate: "KAA 003C",
        status: "unknown",
        unknown_reason: "never_reported",
        position: null,
        since: null,
        place_name: null,
      },
    ],
    counts: { live: 0, stopped: 1, offline: 1, unknown: 1 },
  },
  mapLayers: {
    zone_set_version: 3,
    zones: [
      { id: Z1, name: "Example terminus", lat: -1.2205, lon: 36.8877, radius_m: 150, main: true },
      { id: Z2, name: "Example town", lat: -1.2833, lon: 36.8167, radius_m: 300, main: true },
    ],
    routes: [
      {
        id: "6f1c2a40-0000-4000-8000-0000000000b1",
        origin_zone_id: Z2,
        destination_zone_id: Z1,
        checkpoints: [
          { lat: -1.2712, lon: 36.8379 },
          { lat: -1.2455, lon: 36.8621 },
        ],
      },
    ],
  },
  daySummary: {
    day: "2026-11-24",
    fleet: {
      trips_done: 6,
      trip_distance_m: 84200,
      average_trip_s: 2950,
      mpesa: { state: "received", received_cents: 1240000, per_trip_cents: 310000 },
    },
    vehicles: [
      {
        vehicle_id: V1,
        plate: "KAA 001A",
        trips_done: 4,
        trip_distance_m: 56100,
        average_trip_s: 3010,
        mpesa: { state: "received", received_cents: 1240000, per_trip_cents: 310000 },
      },
      {
        vehicle_id: V2,
        plate: "KAA 002B",
        trips_done: 2,
        trip_distance_m: 28100,
        average_trip_s: 2830,
        mpesa: { state: "not_linked" },
      },
      {
        vehicle_id: V3,
        plate: "KAA 003C",
        trips_done: 0,
        trip_distance_m: 0,
        average_trip_s: null,
        mpesa: { state: "not_linked" },
      },
    ],
  },
} as const;
