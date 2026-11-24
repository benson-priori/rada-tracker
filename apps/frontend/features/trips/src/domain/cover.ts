import type { TripOut } from "./models";

type Span = Pick<TripOut, "started_at" | "ended_at">;

/**
 * The one trip under way at `at`, to preselect for a person; null when none or several are. It is a suggestion only:
 * the API decides whether a payment may be assigned to a trip, with its own window around the trip.
 */
export function tripCovering<T extends Span>(trips: readonly T[], at: string): T | null {
  const moment = Date.parse(at);
  const covering = trips.filter(
    (trip) =>
      Date.parse(trip.started_at) <= moment &&
      (trip.ended_at === null || moment <= Date.parse(trip.ended_at)),
  );

  return covering.length === 1 ? (covering[0] ?? null) : null;
}
