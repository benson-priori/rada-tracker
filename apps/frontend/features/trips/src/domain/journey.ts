import type { TripDetailOut, TripOut } from "./models";

/**
 * Where a trip ended, for a person. A closed trip has no end zone when it stopped outside every zone or was closed
 * stale, so only a trip still open reads as in progress.
 */
export function tripEnd(trip: Pick<TripOut, "end_zone" | "ended_at">): string {
  return trip.end_zone ?? (trip.ended_at ? "Outside named zones" : "In progress");
}

/**
 * The places a trip went through, each once: `via` may already hold the start and the end, so a place that repeats
 * the one before it is dropped. A trip that comes back to a place after another still shows it twice.
 */
export function journeyLine(start: string | null, via: readonly string[], end?: string): string {
  const places = [start ?? "Unknown start", ...via, ...(end === undefined ? [] : [end])];

  return places.filter((place, i) => i === 0 || place !== places[i - 1]).join(" → ");
}

type Reason = TripDetailOut["reasons"][number];
type Judged = Pick<
  TripDetailOut,
  "reasons" | "start_zone" | "end_zone" | "checkpoints_passed" | "checkpoints_total"
>;

const REASONS: Record<Reason, (trip: Judged) => string> = {
  missing_last_checkpoint: (t) =>
    t.end_zone
      ? `Reached ${t.end_zone} but not by the route's last checkpoint`
      : "Did not pass the route's last checkpoint",
  low_checkpoints: (t) =>
    t.checkpoints_passed !== null && t.checkpoints_total !== null
      ? `Passed ${t.checkpoints_passed} of ${t.checkpoints_total} checkpoints in order`
      : "Passed too few of the route's checkpoints in order",
  returned_to_origin: (t) =>
    t.start_zone ? `Came back to ${t.start_zone}` : "Came back to where it started",
  off_route_end: (t) =>
    t.end_zone && t.start_zone
      ? `Ended at ${t.end_zone}, which none of the routes from ${t.start_zone} ends at`
      : "Ended where none of its routes ends",
  timeout: () => "Reached no terminus in time",
  gap: () => "The tracker stopped reporting during the trip",
  too_short: () => "Much shorter than a usual trip",
  too_long: () => "Much longer than a usual trip",
  km_out_of_range: () => "Distance far from a usual trip",
};

/** Why a trip is Partial, one plain line per reason the engine recorded, in the order it recorded them. */
export function partialReasons(trip: Judged): string[] {
  return trip.reasons.map((reason) => REASONS[reason](trip));
}
