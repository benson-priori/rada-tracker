export type { FleetGateway } from "./application/ports/gateway";
export {
  filterLabel,
  FLEET_FILTERS,
  FLEET_STATUSES,
  type FleetFilter,
  type FleetView,
  fleetView,
  matchesPlate,
  offMapLine,
  parseFleetFilter,
  type Placed,
  splitByMap,
  statusLabel,
  unknownReason,
  whereLine,
} from "./domain/live";
export type { VehicleOut } from "./domain/models";
export { createFleetGateway } from "./infrastructure/http-gateway";
export { createLiveFleetGateway, type LiveFleetGateway } from "./infrastructure/live";
export { createFleetPositionsGateway } from "./infrastructure/positions";
export { createVehicleEditor, type VehicleEditor } from "./infrastructure/vehicles";
export { createZoneEditor, type ZoneEditor } from "./infrastructure/zones";
