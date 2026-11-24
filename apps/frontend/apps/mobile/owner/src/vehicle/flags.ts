import type { AlertFilter } from "@rada/alerts";
import { IDLE_AT_TERMINUS } from "@rada/alerts";
import type { AlertOut, FleetVehicleStatus } from "@rada/contracts";
import { formatTime } from "@rada/format";

export const TRACKER_SILENT_TEXT =
  "The tracker isn’t sending data. Check its power and SIM, or relink it.";

/** The one alert list query the vehicle screen needs: this bus's open idle-at-terminus alert, if any. */
export const idleQuery = (vehicleId: string): AlertFilter => ({
  status: "open",
  kind: IDLE_AT_TERMINUS,
  vehicleId,
});

/**
 * The idle flag shows only while the server holds an open idle alert for this bus; the app judges no dwell itself.
 * The server resolves it once the bus starts a trip or leaves the terminus.
 */
export function idleFlag(
  vehicle: Pick<FleetVehicleStatus, "vehicle_id" | "since">,
  alerts: readonly Pick<AlertOut, "vehicle_id" | "kind" | "status" | "since" | "raised_at">[],
): string | null {
  const alert = alerts.find(
    (item) =>
      item.vehicle_id === vehicle.vehicle_id &&
      item.kind === IDLE_AT_TERMINUS &&
      item.status === "open",
  );

  return alert
    ? `Idle longer than usual. No trip recorded since ${formatTime(alert.since ?? vehicle.since ?? alert.raised_at)}.`
    : null;
}
