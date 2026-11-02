import type { ApiTransport } from "@rada/api-client";
import { boundedPage, JobsOutSchema, operationPath } from "@rada/contracts";

import type { InstallGateway } from "../application/ports/gateway";

const listOn =
  (http: ApiTransport, key: "jobs" | "officeJobs"): InstallGateway["list"] =>
  async (params = {}, signal) => {
    const limit = params.limit ?? 100;
    const response = await http.request(operationPath(key), JobsOutSchema, {
      query: { limit, ...(params.status ? { status: params.status } : {}) },
      ...(signal ? { signal } : {}),
    });

    return boundedPage(response.items, limit);
  };

/** The signed-in technician's own jobs. */
export function createInstallGateway(http: ApiTransport): InstallGateway {
  return { list: listOn(http, "jobs") };
}

/** Every fleet's jobs, for the office's installation desk. */
export function createOfficeJobsGateway(http: ApiTransport): InstallGateway {
  return { list: listOn(http, "officeJobs") };
}
