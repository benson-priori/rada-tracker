import type { ApiTransport } from "@rada/api-client";
import { operationPath } from "@rada/contracts";
import {
  InstallInstallRequestSchema,
  InstallJobCheckSchema,
  InstallJobDeviceStatusSchema,
  InstallJobPhotoSchema,
  InstallJobSchema,
  InstallTechnicianSchema,
  type ListParams,
  pageQuery,
  pageSchema,
} from "@rada/contracts";
import { z } from "zod";
const id = (value: string) => z.string().uuid().parse(value);

export function createInstallOperations(http: ApiTransport) {
  return {
    get: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobGet", {
          jobId: id(jobId),
        }),
        InstallJobSchema,
        signal
          ? {
              signal,
            }
          : {},
      ),
    requests: (params: ListParams = {}, signal?: AbortSignal) =>
      http.request(operationPath("installRequests"), pageSchema(InstallInstallRequestSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
    technicians: (params: ListParams = {}, signal?: AbortSignal) =>
      http.request(operationPath("technicians"), pageSchema(InstallTechnicianSchema), {
        query: pageQuery(params),
        ...(signal
          ? {
              signal,
            }
          : {}),
      }),
    scan: (jobId: string, imei: string) =>
      http.request(
        operationPath("jobScan", {
          jobId: id(jobId),
        }),
        InstallJobSchema,
        {
          method: "POST",
          body: {
            imei: z
              .string()
              .regex(/^\d{15}$/)
              .parse(imei),
          },
        },
      ),
    status: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobStatus", {
          jobId: id(jobId),
        }),
        InstallJobDeviceStatusSchema,
        signal
          ? {
              signal,
            }
          : {},
      ),
    checks: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobChecks", {
          jobId: id(jobId),
        }),
        pageSchema(InstallJobCheckSchema),
        signal
          ? {
              signal,
            }
          : {},
      ),
    beginCheck: (jobId: string, kind: "power" | "ignition" | "gps" | "sim") =>
      http.request(
        operationPath("jobCheckBegin", {
          jobId: id(jobId),
          kind,
        }),
        z.object({
          started_at: z.string().datetime({
            offset: true,
          }),
        }),
        {
          method: "POST",
          body: {
            restart: false,
          },
        },
      ),
    activate: (jobId: string) =>
      http.request(
        operationPath("jobActivate", {
          jobId: id(jobId),
        }),
        InstallJobSchema,
        {
          method: "POST",
        },
      ),
    uploadPhoto: (jobId: string, form: FormData, kind: "before" | "after") =>
      http.request(
        operationPath("jobPhotos", {
          jobId: id(jobId),
        }),
        InstallJobPhotoSchema,
        {
          method: "POST",
          body: form,
          query: {
            kind,
          },
        },
      ),
    photos: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobPhotosList", {
          jobId: id(jobId),
        }),
        pageSchema(InstallJobPhotoSchema),
        signal
          ? {
              signal,
            }
          : {},
      ),
    phonePosition: (
      jobId: string,
      fix: {
        lat: number;
        lon: number;
        accuracy_m: number;
      },
    ) =>
      http.request(
        operationPath("jobPhonePosition", {
          jobId: id(jobId),
        }),
        z.object({
          status: z.literal("accepted"),
        }),
        {
          method: "POST",
          body: fix,
        },
      ),
  };
}
