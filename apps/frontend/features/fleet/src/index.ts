export type { FleetVehicle } from "./domain/models";
export type { FleetGateway } from "./application/ports/gateway";
export { createFleetGateway } from "./infrastructure/http-gateway";
export { createFleetPositionsGateway } from "./infrastructure/positions";
