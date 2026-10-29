import type { ApiTransport } from "@rada/api-client";
import { createAuditGateway } from "@rada/audit";
import { createBillingGateway } from "@rada/billing";
import { createDevicesGateway } from "@rada/devices";
import { createIdentityGateway } from "@rada/identity";
import { createInstallGateway, createInstallOperations } from "@rada/install";
import { createTenancyGateway } from "@rada/tenancy";

export function createOfficeServices(http: ApiTransport) {
  return {
    customers: createTenancyGateway(http),
    packages: createBillingGateway(http),
    devices: createDevicesGateway(http),
    jobs: createInstallGateway(http),
    install: createInstallOperations(http),
    identity: createIdentityGateway(http),
    audit: createAuditGateway(http),
  };
}

export type OfficeServices = ReturnType<typeof createOfficeServices>;
