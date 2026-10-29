import type { ApiTransport } from "@rada/api-client";
import { createTenancyGateway } from "@rada/tenancy";
import { createBillingGateway } from "@rada/billing";
import { createDevicesGateway } from "@rada/devices";
import { createInstallGateway, createInstallOperations } from "@rada/install";
import { createIdentityGateway } from "@rada/identity";
import { createAuditGateway } from "@rada/audit";
export function createOfficeServices(http: ApiTransport) {
  return {
    customers: createTenancyGateway(http),
    packages: createBillingGateway(http),
    devices: createDevicesGateway(http),
    jobs: createInstallGateway(http),
    install: createInstallOperations(http),
    identity: createIdentityGateway(http),
    audit: createAuditGateway(http)
  };
}
export type OfficeServices = ReturnType<typeof createOfficeServices>;
