import type { FleetStatusKind, FleetVehicleStatus } from "@rada/contracts";

/** The order the owner reads statuses in: the fleet at work first, then what needs a look. */
export const FLEET_STATUSES: readonly FleetStatusKind[] = ["stopped", "live", "offline", "unknown"];

export type FleetFilter = "all" | FleetStatusKind;

export const FLEET_FILTERS: readonly FleetFilter[] = ["all", ...FLEET_STATUSES];

const STATUS_WORDS: Record<FleetStatusKind, { short: string; long: string }> = {
  live: { short: "Reporting", long: "Reporting" },
  stopped: { short: "Stopped", long: "Stopped" },
  offline: { short: "No signal", long: "No signal" },
  unknown: { short: "Not shared", long: "Status not shared" },
};

const UNKNOWN_REASONS: Record<NonNullable<FleetVehicleStatus["unknown_reason"]>, string> = {
  no_tracker: "No tracker is linked to this vehicle.",
  never_reported: "Its tracker has not reported yet.",
  unverified: "Its last position could not be verified.",
};

export function statusLabel(kind: FleetStatusKind): string {
  return STATUS_WORDS[kind].long;
}

export function filterLabel(filter: FleetFilter): string {
  return filter === "all" ? "All" : STATUS_WORDS[filter].short;
}

export function parseFleetFilter(value: unknown): FleetFilter {
  return FLEET_FILTERS.find((filter) => filter === value) ?? "all";
}

/** One line on where a vehicle is: a stopped bus names its place, any other status reads as itself. */
export function whereLine(vehicle: Pick<FleetVehicleStatus, "status" | "place_name">): string {
  if (vehicle.status === "stopped" && vehicle.place_name) {
    return `Stopped at ${vehicle.place_name}`;
  }

  return statusLabel(vehicle.status);
}

const COMPASS = [
  "north",
  "north-east",
  "east",
  "south-east",
  "south",
  "south-west",
  "west",
  "north-west",
] as const;

/** Which way a vehicle is heading, in degrees from north. A standing tracker repeats its last heading, so only a moving one has any. */
export function headingOf(vehicle: Pick<FleetVehicleStatus, "status" | "position">): number | null {
  return vehicle.status === "live" ? (vehicle.position?.heading ?? null) : null;
}

export function headingLine(
  vehicle: Pick<FleetVehicleStatus, "status" | "position">,
): string | null {
  const heading = headingOf(vehicle);

  return heading === null ? null : `heading ${COMPASS[Math.round(heading / 45) % COMPASS.length]}`;
}

export function unknownReason(vehicle: Pick<FleetVehicleStatus, "unknown_reason">): string | null {
  return vehicle.unknown_reason ? UNKNOWN_REASONS[vehicle.unknown_reason] : null;
}

const compact = (text: string) => text.replace(/\s+/g, "").toUpperCase();

export function matchesPlate(plate: string, query: string): boolean {
  return compact(plate).includes(compact(query));
}

export interface FleetView<T> {
  rows: T[];
  counts: Record<FleetFilter, number>;
}

/** The rows for one filter and the count each filter would show, both narrowed by the plate search. */
export function fleetView<T extends Pick<FleetVehicleStatus, "plate" | "status">>(
  items: readonly T[],
  filter: FleetFilter,
  query: string,
): FleetView<T> {
  const searched = items.filter((item) => matchesPlate(item.plate, query));
  const counts = Object.fromEntries(
    FLEET_FILTERS.map((each) => [
      each,
      each === "all" ? searched.length : searched.filter((item) => item.status === each).length,
    ]),
  ) as Record<FleetFilter, number>;

  return {
    rows: filter === "all" ? searched : searched.filter((item) => item.status === filter),
    counts,
  };
}

export type Placed<T extends Pick<FleetVehicleStatus, "position">> = T & {
  position: NonNullable<T["position"]>;
};

/** A vehicle without a reported position is listed, never drawn at a guessed spot. */
export function splitByMap<T extends Pick<FleetVehicleStatus, "position">>(
  items: readonly T[],
): { onMap: Placed<T>[]; offMap: T[] } {
  const onMap: Placed<T>[] = [];
  const offMap: T[] = [];
  for (const item of items) {
    if (item.position) {
      onMap.push(item as Placed<T>);
    } else {
      offMap.push(item);
    }
  }

  return { onMap, offMap };
}

export function offMapLine(
  offMap: readonly Pick<FleetVehicleStatus, "plate" | "status">[],
): string | null {
  return offMap.length
    ? `Not on the map: ${offMap
        .map((item) => `${item.plate} (${statusLabel(item.status).toLowerCase()})`)
        .join(", ")}.`
    : null;
}
