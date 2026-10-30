import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  ZoneDraftOutSchema,
  type ZoneIn,
  ZoneInSchema,
  ZoneOutSchema,
  ZonePublishInSchema,
  ZoneSetOutSchema,
} from "@rada/contracts";
import { z } from "zod";

/** The API checks `zones_edit` on every call, and a step-up on publish. */
export function createZoneEditor(http: ApiTransport) {
  return {
    draft: (signal?: AbortSignal) =>
      http.request(operationPath("zoneDraft"), ZoneDraftOutSchema, signal ? { signal } : {}),
    open: () =>
      http.request(operationPath("zoneDraftOpen"), ZoneDraftOutSchema, {
        method: "POST",
        body: {},
      }),
    add: (input: ZoneIn) =>
      http.request(operationPath("zoneAdd"), ZoneOutSchema, {
        method: "POST",
        body: ZoneInSchema.parse(input),
      }),
    replace: (zoneId: string, input: ZoneIn) =>
      http.request(operationPath("zoneReplace", { zoneId }), ZoneOutSchema, {
        method: "PUT",
        body: ZoneInSchema.parse(input),
      }),
    remove: (zoneId: string) =>
      http.request(operationPath("zoneRemove", { zoneId }), z.undefined(), { method: "DELETE" }),
    publish: (tag: string) =>
      http.request(operationPath("zonePublish"), ZoneSetOutSchema, {
        method: "POST",
        body: ZonePublishInSchema.parse({ tag }),
      }),
  };
}

export type ZoneEditor = ReturnType<typeof createZoneEditor>;
