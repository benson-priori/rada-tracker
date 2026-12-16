export type { ReportsGateway } from "./application/ports/gateway";
export type { DatedPage, FleetDayOut } from "./domain/models";
export { pageBounds } from "./domain/models";
export { createReportsGateway } from "./infrastructure/http-gateway";
