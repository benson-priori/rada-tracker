import { formatDistance, formatMoney, formatTime, tripStatus } from "@rada/format";

import { tripEnd } from "./journey";
import type { TripOut } from "./models";

type Listed = Pick<
  TripOut,
  | "start_zone"
  | "end_zone"
  | "started_at"
  | "ended_at"
  | "distance_m"
  | "duration_s"
  | "taken_cents"
  | "status"
>;

/** One trip in a list: from → to, when, how far and long, and the M-Pesa it took. */
export function tripRow(trip: Listed) {
  return {
    from: trip.start_zone ?? "Unknown start",
    to: tripEnd(trip),
    started: formatTime(trip.started_at),
    ended: trip.ended_at ? formatTime(trip.ended_at) : "now",
    distance: formatDistance(trip.distance_m),
    minutes: trip.duration_s === null ? null : `${Math.round(trip.duration_s / 60)} min`,
    mpesa: formatMoney(trip.taken_cents),
    status: tripStatus(trip.status).label,
  };
}
