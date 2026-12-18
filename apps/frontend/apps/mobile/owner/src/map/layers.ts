import type { FleetVehicleStatus, MapLayers } from "@rada/contracts";
import { statusColors } from "@rada/design-tokens";
import { headingLine, splitByMap, whereLine } from "@rada/fleet";
import { formatTime } from "@rada/format";
import type { MapPin, MapZoneMark } from "@rada/ui-native/map";

import type { NamedPlace } from "./area";
import { type BusStyles, busStyleFor } from "./bus-looks";

/** One line for a vehicle on the map: where it is and, when known, since when and which way it is heading. */
export function pinLine(
  vehicle: Pick<FleetVehicleStatus, "status" | "place_name" | "since" | "position">,
) {
  return [
    whereLine(vehicle),
    vehicle.since ? `since ${formatTime(vehicle.since)}` : null,
    headingLine(vehicle),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** A pin for each vehicle with a reported position, at that position; the rest go to "Not on the map". Each bus is
 *  drawn the way this phone chose, and its status colour stays on its plate whatever colour it was given. */
export function vehiclePins(
  items: readonly FleetVehicleStatus[],
  { open, styles = {} }: { open?: (vehicleId: string) => void; styles?: BusStyles } = {},
): MapPin[] {
  return splitByMap(items).onMap.map((vehicle) => {
    const status = statusColors[vehicle.status];
    const { look, color } = busStyleFor(styles, vehicle.vehicle_id);

    return {
      key: vehicle.vehicle_id,
      lat: vehicle.position.lat,
      lon: vehicle.position.lon,
      color: color ?? status,
      title: vehicle.plate,
      description: pinLine(vehicle),
      bus: { plate: vehicle.plate, heading: vehicle.position.heading, look, status },
      ...(open ? { onPress: () => open(vehicle.vehicle_id) } : {}),
    };
  });
}

/** Where to centre the map for one bus: its own pin, or nowhere when it has no reported position. */
export function focusOn(
  pins: readonly MapPin[],
  vehicleId: string | null,
): { lat: number; lon: number } | null {
  const pin = vehicleId ? pins.find((item) => item.key === vehicleId) : undefined;

  return pin ? { lat: pin.lat, lon: pin.lon } : null;
}

export function zoneMarks(layers: MapLayers | null): MapZoneMark[] {
  return (layers?.zones ?? []).map((zone) => ({
    key: zone.id,
    lat: zone.lat,
    lon: zone.lon,
    name: zone.name,
    radiusM: zone.radius_m,
    main: zone.main,
  }));
}

export function namedPlaces(layers: MapLayers | null): NamedPlace[] {
  return (layers?.zones ?? []).map((zone) => ({
    id: zone.id,
    name: zone.name,
    aliases: zone.aliases,
    lat: zone.lat,
    lon: zone.lon,
    radiusM: zone.radius_m,
  }));
}

export function checkpoints(layers: MapLayers | null) {
  return (layers?.routes ?? []).flatMap((route) => route.checkpoints);
}
