import type { FleetVehicleStatus, LiveTripOut, TripTrack } from "@rada/contracts";
import { formatDistance, formatTime } from "@rada/format";

type Spot = NonNullable<FleetVehicleStatus["position"]>;
type Point = { lat: number; lon: number };

const JUST_NOW_S = 15;
const TRAIL_MAX = 5_000;

/** The spots read while following, oldest first; the same list comes back when the tracker has sent nothing newer. */
export function extendTrail(trail: readonly Spot[], spot: Spot | null): readonly Spot[] {
  const last = trail.at(-1);
  if (!spot || (last && Date.parse(spot.time) <= Date.parse(last.time))) {
    return trail;
  }

  return [...trail, spot].slice(-TRAIL_MAX);
}

/** The trip's own track, then only what was seen after its last point, so the line never doubles back over itself. */
export function followLine(
  track: Pick<TripTrack, "points"> | null,
  trail: readonly Spot[],
): Point[] {
  const last = track?.points.at(-1);
  const seen = last ? trail.filter((spot) => Date.parse(spot.time) > Date.parse(last.time)) : trail;

  return [...(track?.points ?? []), ...seen].map(({ lat, lon }) => ({ lat, lon }));
}

export function agoLine(time: string, now: number): string {
  const seconds = Math.max(0, Math.round((now - Date.parse(time)) / 1000));
  if (seconds < JUST_NOW_S) {
    return "Updated just now";
  }
  if (seconds < 60) {
    return `Updated ${seconds} s ago`;
  }

  return seconds < 3600
    ? `Updated ${Math.floor(seconds / 60)} min ago`
    : `Last seen at ${formatTime(time)}`;
}

export function tripTime(startedAt: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(startedAt)) / 60_000));

  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** What the card under a followed bus says; a bus between trips has a speed and no trip figures. */
export function followFigures(
  vehicle: Pick<FleetVehicleStatus, "position" | "status">,
  trip: LiveTripOut | null,
  now: number,
) {
  const speed = vehicle.position?.speed_kmh;
  const known = vehicle.status === "live" || vehicle.status === "stopped";

  return {
    items: [
      { label: "Speed", value: known && typeof speed === "number" ? `${speed} km/h` : "–" },
      { label: "Trip time", value: trip ? tripTime(trip.started_at, now) : "–" },
      { label: "Trip distance", value: trip ? formatDistance(trip.distance_m) : "–" },
    ],
    trip: trip
      ? `Trip started ${trip.start_zone ? `from ${trip.start_zone} ` : ""}at ${formatTime(trip.started_at)}`
      : "Not on a trip now",
  };
}

export const directionsUrl = ({ lat, lon }: Point): string =>
  `https://www.google.com/maps/dir/?api=1&destination=${lat},${lon}`;
