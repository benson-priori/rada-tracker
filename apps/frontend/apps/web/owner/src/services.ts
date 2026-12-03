import { createAlertCommands, createAlertsGateway } from "@rada/alerts";
import type { ApiTransport } from "@rada/api-client";
import {
  createFleetGateway,
  createFleetPositionsGateway,
  createStageSuggestions,
  createVehicleEditor,
  createZoneEditor,
} from "@rada/fleet";
import { createIdentityGateway } from "@rada/identity";
import {
  createCashReadGateway,
  createPaymentCommands,
  createPaymentsGateway,
  createUnmatchedPaymentsGateway,
} from "@rada/payments";
import { createReportsGateway } from "@rada/reports";
import { createMembersGateway, createTransfersGateway } from "@rada/tenancy";
import { createFleetNoiseGateway, createTripsGateway } from "@rada/trips";

export function createOwnerServices(http: ApiTransport) {
  return {
    fleet: createFleetGateway(http),
    positions: createFleetPositionsGateway(http),
    zoneEditor: createZoneEditor(http),
    stageSuggestions: createStageSuggestions(http),
    vehicleEditor: createVehicleEditor(http),
    trips: createTripsGateway(http),
    noise: createFleetNoiseGateway(http),
    alerts: createAlertsGateway(http),
    alertCommands: createAlertCommands(http),
    reports: createReportsGateway(http),
    payments: createPaymentsGateway(http),
    paymentCommands: createPaymentCommands(http),
    unmatched: createUnmatchedPaymentsGateway(http),
    members: createMembersGateway(http),
    transfers: createTransfersGateway(http),
    identity: createIdentityGateway(http),
    cash: createCashReadGateway(http),
  };
}

export type OwnerServices = ReturnType<typeof createOwnerServices>;
