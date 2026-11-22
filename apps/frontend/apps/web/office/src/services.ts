import { createSmsWordings } from "@rada/alerts";
import type { ApiTransport } from "@rada/api-client";
import { createAuditGateway } from "@rada/audit";
import { createBillingGateway } from "@rada/billing";
import { createDeviceCommands, createDevicesGateway } from "@rada/devices";
import { createIdentityGateway, createUserCommands } from "@rada/identity";
import { createInstallOperations, createOfficeJobsGateway } from "@rada/install";
import { createFleetCommands, createTenancyGateway, createTransfersGateway } from "@rada/tenancy";
import { createEngineThresholdsGateway, createOfficeNoiseGateway } from "@rada/trips";

export function createOfficeServices(http: ApiTransport) {
  return {
    customers: createTenancyGateway(http),
    transfers: createTransfersGateway(http),
    noise: createOfficeNoiseGateway(http),
    thresholds: createEngineThresholdsGateway(http),
    fleetCommands: createFleetCommands(http),
    packages: createBillingGateway(http),
    devices: createDevicesGateway(http),
    deviceCommands: createDeviceCommands(http),
    jobs: createOfficeJobsGateway(http),
    install: createInstallOperations(http),
    identity: createIdentityGateway(http),
    userCommands: createUserCommands(http),
    audit: createAuditGateway(http),
    smsWordings: createSmsWordings(http),
  };
}

export type OfficeServices = ReturnType<typeof createOfficeServices>;
