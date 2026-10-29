import type { ApiTransport } from "@rada/api-client";
import { createFleetGateway, createFleetPositionsGateway } from "@rada/fleet";
import { createTripsGateway } from "@rada/trips";
import { createAlertsGateway, createAlertCommands } from "@rada/alerts";
import { createReportsGateway } from "@rada/reports";
import { createPaymentsGateway, createPaymentCommands, createUnmatchedPaymentsGateway, createCashReadGateway } from "@rada/payments";
import { createMembersGateway } from "@rada/tenancy";
import { createIdentityGateway } from "@rada/identity";
export function createOwnerServices(http: ApiTransport) {
  return {
    fleet: createFleetGateway(http),
    positions: createFleetPositionsGateway(http),
    trips: createTripsGateway(http),
    alerts: createAlertsGateway(http),
    alertCommands: createAlertCommands(http),
    reports: createReportsGateway(http),
    payments: createPaymentsGateway(http),
    paymentCommands: createPaymentCommands(http),
    unmatched: createUnmatchedPaymentsGateway(http),
    members: createMembersGateway(http),
    identity: createIdentityGateway(http),
    cash: createCashReadGateway(http)
  };
}
export type OwnerServices = ReturnType<typeof createOwnerServices>;
