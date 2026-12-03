import { createAlertRules, createSmsWordings } from "@rada/alerts";
import type { ApiTransport } from "@rada/api-client";
import { createAuditGateway } from "@rada/audit";
import { createBillingGateway } from "@rada/billing";
import { createDeviceCommands, createDevicesGateway } from "@rada/devices";
import {
  createStaffVehicleCommands,
  createStaffVehiclesGateway,
  createStageNames,
} from "@rada/fleet";
import {
  createDeletionQueue,
  createIdentityGateway,
  createPhoneApprovals,
  createUserCommands,
} from "@rada/identity";
import { createInstallOperations, createOfficeJobsGateway } from "@rada/install";
import { createFleetCommands, createTenancyGateway, createTransfersGateway } from "@rada/tenancy";
import { createEngineThresholdsGateway, createOfficeNoiseGateway } from "@rada/trips";

import { createWaitingPhones } from "./waiting-phones";

export function createOfficeServices(http: ApiTransport) {
  const phones = createPhoneApprovals(http);

  return {
    customers: createTenancyGateway(http),
    transfers: createTransfersGateway(http),
    noise: createOfficeNoiseGateway(http),
    thresholds: createEngineThresholdsGateway(http),
    fleetCommands: createFleetCommands(http),
    packages: createBillingGateway(http),
    devices: createDevicesGateway(http),
    deviceCommands: createDeviceCommands(http),
    vehicles: createStaffVehiclesGateway(http),
    vehicleCommands: createStaffVehicleCommands(http),
    stageNames: createStageNames(http),
    jobs: createOfficeJobsGateway(http),
    install: createInstallOperations(http),
    identity: createIdentityGateway(http),
    userCommands: createUserCommands(http),
    phones,
    waitingPhones: createWaitingPhones(phones),
    deletions: createDeletionQueue(http),
    audit: createAuditGateway(http),
    smsWordings: createSmsWordings(http),
    alertRules: createAlertRules(http),
  };
}

export type OfficeServices = ReturnType<typeof createOfficeServices>;
