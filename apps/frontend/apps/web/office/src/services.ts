import type { ApiTransport } from "@rada/api-client";
import { createAuditGateway } from "@rada/audit";
import { createBillingGateway } from "@rada/billing";
import { createDeviceCommands, createDevicesGateway } from "@rada/devices";
import { createIdentityGateway, createUserCommands } from "@rada/identity";
import { createInstallGateway, createInstallOperations } from "@rada/install";
import { createFleetCommands, createTenancyGateway } from "@rada/tenancy";

export function createOfficeServices(http: ApiTransport) {
  return {
    customers: createTenancyGateway(http),
    fleetCommands: createFleetCommands(http),
    packages: createBillingGateway(http),
    devices: createDevicesGateway(http),
    deviceCommands: createDeviceCommands(http),
    jobs: createInstallGateway(http),
    install: createInstallOperations(http),
    identity: createIdentityGateway(http),
    userCommands: createUserCommands(http),
    audit: createAuditGateway(http),
  };
}

export type OfficeServices = ReturnType<typeof createOfficeServices>;
