import type { AlertOut, FleetStatusKind, TripOut } from "@rada/contracts";
import type { FleetFilter } from "@rada/fleet";

/**
 * The routes the tracking screens open, as owner-app-shell registers them in src/navigation/routes.ts (tabs inside
 * the root stack). Replace with an import of those types once both lanes are merged.
 */
export type TrackingRoutes = {
  Home: undefined;
  Fleet: { status?: FleetStatusKind } | undefined;
  Alerts: { alertId: string; notice: string } | undefined;
  Account: undefined;
  Vehicle: { vehicleId: string };
  Trip: { tripId: string; vehicleId: string };
  FullMap: { vehicleId?: string } | undefined;
  Money: undefined;
};

export type Target = {
  [K in keyof TrackingRoutes]: { screen: K; params: TrackingRoutes[K] };
}[keyof TrackingRoutes];

export const fleetTarget = (filter: FleetFilter): Target =>
  filter === "all"
    ? { screen: "Fleet", params: undefined }
    : { screen: "Fleet", params: { status: filter } };

export const vehicleTarget = (vehicleId: string): Target => ({
  screen: "Vehicle",
  params: { vehicleId },
});

export const tripTarget = (trip: Pick<TripOut, "id" | "vehicle_id">): Target => ({
  screen: "Trip",
  params: { tripId: trip.id, vehicleId: trip.vehicle_id },
});

export const fullMapTarget = (vehicleId?: string): Target => ({
  screen: "FullMap",
  params: vehicleId ? { vehicleId } : undefined,
});

export const moneyTarget: Target = { screen: "Money", params: undefined };

/** Money is registered only for a member who may see payments while the API offers Hesabu, as navigation gates it. */
export function canOpenMoney(
  permissions: readonly string[],
  hesabuOffered: boolean,
  demo: boolean,
): boolean {
  return permissions.includes("payments_view") && (demo || hesabuOffered);
}

export const alertsTarget: Target = { screen: "Alerts", params: undefined };

/** An alert about one bus opens that bus; a fleet-wide alert has nowhere further to go. */
export function alertTarget(alert: Pick<AlertOut, "vehicle_id">): Target | null {
  return alert.vehicle_id ? vehicleTarget(alert.vehicle_id) : null;
}
