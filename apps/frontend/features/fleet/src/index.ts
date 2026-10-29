export type { FleetGateway } from "./application/ports/gateway";
export type { VehicleOut } from "./domain/models";
export { createFleetGateway } from "./infrastructure/http-gateway";
export { createFleetPositionsGateway } from "./infrastructure/positions";
