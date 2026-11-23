import type { ApiTransport } from "@rada/api-client";
import {
  CheckRunOutSchema,
  DeviceStatusOutSchema,
  IdentifyOutSchema,
  IdentifyReplyOutSchema,
  InstallInstallRequestSchema,
  InstallTechnicianSchema,
  JobChecksOutSchema,
  JobOutSchema,
  JobPhotoOutSchema,
  JobPhotosOutSchema,
  JobPositionsOutSchema,
  type ListParams,
  operationPath,
  pageQuery,
  pageSchema,
  PhoneFixInSchema,
  ReturnInSchema,
  ScanInSchema,
  WindowOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { InstallCheckKind } from "../domain/readiness";
const id = (value: string) => z.string().uuid().parse(value);
const signalled = (signal?: AbortSignal) => (signal ? { signal } : {});

export function createInstallOperations(http: ApiTransport) {
  return {
    get: (jobId: string, signal?: AbortSignal) =>
      http.request(operationPath("jobGet", { jobId: id(jobId) }), JobOutSchema, signalled(signal)),
    requests: (params: ListParams = {}, signal?: AbortSignal) =>
      http.request(operationPath("installRequests"), pageSchema(InstallInstallRequestSchema), {
        query: pageQuery(params),
        ...signalled(signal),
      }),
    technicians: (params: ListParams = {}, signal?: AbortSignal) =>
      http.request(operationPath("technicians"), pageSchema(InstallTechnicianSchema), {
        query: pageQuery(params),
        ...signalled(signal),
      }),
    scan: (jobId: string, imei: string) =>
      http.request(operationPath("jobScan", { jobId: id(jobId) }), JobOutSchema, {
        method: "POST",
        body: ScanInSchema.parse({ imei }),
      }),
    identify: (jobId: string) =>
      http.request(operationPath("jobIdentify", { jobId: id(jobId) }), IdentifyOutSchema, {
        method: "POST",
      }),
    identifyReply: (jobId: string, commandId: number, signal?: AbortSignal) =>
      http.request(
        operationPath("jobIdentifyReply", {
          jobId: id(jobId),
          commandId: String(z.number().int().positive().parse(commandId)),
        }),
        IdentifyReplyOutSchema,
        signalled(signal),
      ),
    status: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobStatus", { jobId: id(jobId) }),
        DeviceStatusOutSchema,
        signalled(signal),
      ),
    positions: (jobId: string, since?: string, signal?: AbortSignal) =>
      http.request(operationPath("jobPositions", { jobId: id(jobId) }), JobPositionsOutSchema, {
        ...(since ? { query: { since: z.string().datetime({ offset: true }).parse(since) } } : {}),
        ...signalled(signal),
      }),
    checks: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobChecks", { jobId: id(jobId) }),
        JobChecksOutSchema,
        signalled(signal),
      ),
    beginCheck: (jobId: string, kind: InstallCheckKind) =>
      http.request(operationPath("jobCheckBegin", { jobId: id(jobId), kind }), WindowOutSchema, {
        method: "POST",
        body: { restart: false },
      }),
    runCheck: (jobId: string, kind: InstallCheckKind, phone?: z.input<typeof PhoneFixInSchema>) =>
      http.request(operationPath("jobCheckRun", { jobId: id(jobId), kind }), CheckRunOutSchema, {
        method: "POST",
        body: phone ? { phone: PhoneFixInSchema.parse(phone) } : {},
      }),
    activate: (jobId: string) =>
      http.request(operationPath("jobActivate", { jobId: id(jobId) }), JobOutSchema, {
        method: "POST",
      }),
    returnJob: (jobId: string, reason: string) =>
      http.request(operationPath("jobReturn", { jobId: id(jobId) }), JobOutSchema, {
        method: "POST",
        body: ReturnInSchema.parse({ reason: reason.trim() }),
      }),
    uploadPhoto: (jobId: string, form: FormData, kind: "before" | "after") =>
      http.request(operationPath("jobPhotos", { jobId: id(jobId) }), JobPhotoOutSchema, {
        method: "POST",
        body: form,
        query: { kind },
      }),
    photos: (jobId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("jobPhotosList", { jobId: id(jobId) }),
        JobPhotosOutSchema,
        signalled(signal),
      ),
  };
}
