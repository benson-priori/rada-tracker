import type { ApiTransport } from "@rada/api-client";
import {
  boundedPage,
  JobsOutSchema,
  numberedPage,
  operationPath,
  StaffJobsOutSchema,
} from "@rada/contracts";

import type { InstallGateway } from "../application/ports/gateway";

/** The signed-in technician's own jobs. */
export function createInstallGateway(http: ApiTransport): InstallGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("jobs"), JobsOutSchema, {
        query: { limit, ...(params.status ? { status: params.status } : {}) },
        ...(signal ? { signal } : {}),
      });

      return boundedPage(response.items, limit);
    },
  };
}

/** Every fleet's jobs, for the office's installation desk. */
export function createOfficeJobsGateway(http: ApiTransport): InstallGateway {
  return {
    async list(params = {}, signal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("officeJobs"), StaffJobsOutSchema, {
        query: {
          limit,
          ...(params.offset ? { offset: params.offset } : {}),
          ...(params.q ? { q: params.q } : {}),
          ...(params.status ? { status: params.status } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return numberedPage(response.items, response.total);
    },
  };
}
