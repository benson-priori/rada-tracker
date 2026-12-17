import type { z } from "zod";

import {
  DayFiguresOutSchema,
  DaySummaryOutSchema,
  FleetStatusOutSchema,
  FleetVehicleStatusOutSchema,
  MapLayersOutSchema,
  MapRouteOutSchema,
  TrackPointOutSchema,
  TripTrackOutSchema,
  VehicleDayFiguresOutSchema,
  ZoneOutSchema,
} from "./generated/api";

/**
 * Owner app tracking reads, under the names the screens were built against. Each is the generated schema of its route,
 * so the API stays the one source of these shapes.
 * A null is never a zero: it means the figure is not known or not shared, and the screen says so.
 */

/** GET /trips/{trip_id}/track: the trip's own cleaned GPS track, oldest first, never a routed line. */
export const TrackPointSchema = TrackPointOutSchema;
export const TripTrackSchema = TripTrackOutSchema;

/** GET /live/status: each vehicle as live, stopped, offline or unknown, with every status counted. */
export const FleetStatusKindSchema = FleetVehicleStatusOutSchema.shape.status;
export const FleetVehicleStatusSchema = FleetVehicleStatusOutSchema;
export const FleetStatusSchema = FleetStatusOutSchema;

/** GET /live/layers: the published zones and learned routes to draw, or none before a zone set is published. */
export const MapZoneSchema = ZoneOutSchema;
export const MapRouteSchema = MapRouteOutSchema;
export const MapLayersSchema = MapLayersOutSchema;

/** GET /reports/day-summary: the day's figures for the fleet and each vehicle. */
export const MpesaFigureSchema = DayFiguresOutSchema.shape.mpesa;
export const DayFiguresSchema = DayFiguresOutSchema;
export const VehicleDayFiguresSchema = VehicleDayFiguresOutSchema;
export const DaySummarySchema = DaySummaryOutSchema;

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
      {
        id: Z1,
        name: "Example terminus",
        aliases: [],
        lat: -1.2205,
        lon: 36.8877,
        radius_m: 150,
        main: true,
      },
      {
        id: Z2,
        name: "Example town",
        aliases: [],
        lat: -1.2833,
        lon: 36.8167,
        radius_m: 300,
        main: true,
      },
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
      km_m: 103400,
      mpesa: { state: "received", received_cents: 1240000, per_trip_cents: 310000 },
    },
    vehicles: [
      {
        vehicle_id: V1,
        plate: "KAA 001A",
        trips_done: 4,
        trip_distance_m: 56100,
        average_trip_s: 3010,
        km_m: 62700,
        mpesa: { state: "received", received_cents: 1240000, per_trip_cents: 310000 },
      },
      {
        vehicle_id: V2,
        plate: "KAA 002B",
        trips_done: 2,
        trip_distance_m: 28100,
        average_trip_s: 2830,
        km_m: 28400,
        mpesa: { state: "not_linked" },
      },
      {
        vehicle_id: V3,
        plate: "KAA 003C",
        trips_done: 0,
        trip_distance_m: 0,
        average_trip_s: null,
        km_m: 12300,
        mpesa: { state: "not_linked" },
      },
    ],
  },
} as const;
