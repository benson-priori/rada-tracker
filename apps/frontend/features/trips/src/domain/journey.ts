import type { TripOut } from "./models";

/**
 * Where a trip ended, for a person. A closed trip has no end zone when it stopped outside every zone or was closed
 * stale, so only a trip still open reads as in progress.
 */
export function tripEnd(trip: Pick<TripOut, "end_zone" | "ended_at">): string {
  return trip.end_zone ?? (trip.ended_at ? "Outside named zones" : "In progress");
}
