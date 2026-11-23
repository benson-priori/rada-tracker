import type { ApiTransport } from "@rada/api-client";
import {
  apiQueries,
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
      const query = apiQueries.jobs_list_jobs_get.parse({
        limit: params.limit ?? 100,
        ...(params.status ? { status: params.status } : {}),
        ...(params.from ? { from: params.from } : {}),
        ...(params.to ? { to: params.to } : {}),
      });
      const response = await http.request(operationPath("jobs"), JobsOutSchema, {
        query,
        ...(signal ? { signal } : {}),
      });

      return boundedPage(response.items, query.limit ?? 100);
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
          ...(params.from ? { from: params.from } : {}),
          ...(params.to ? { to: params.to } : {}),
        },
        ...(signal ? { signal } : {}),
      });

      return numberedPage(response.items, response.total);
    },
  };
}
