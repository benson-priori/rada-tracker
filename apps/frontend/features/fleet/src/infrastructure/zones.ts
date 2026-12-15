import type { ApiTransport } from "@rada/api-client";
import {
  type AreaIn,
  AreaInSchema,
  operationPath,
  ZoneDraftOutSchema,
  type ZoneIn,
  ZoneInSchema,
  type ZoneNamesIn,
  ZoneNamesInSchema,
  ZoneOutSchema,
  ZonePublishInSchema,
  ZoneSetOutSchema,
} from "@rada/contracts";
import { z } from "zod";

/** The API checks `zones_edit` on every call, and a step-up on publish and on naming an area or a place. */
export function createZoneEditor(http: ApiTransport) {
  return {
    nameArea: (input: AreaIn) =>
      http.request(operationPath("areaName"), ZoneOutSchema, {
        method: "POST",
        body: AreaInSchema.parse(input),
      }),
    setNames: (zoneId: string, input: ZoneNamesIn) =>
      http.request(operationPath("zoneNames", { zoneId }), ZoneOutSchema, {
        method: "PUT",
        body: ZoneNamesInSchema.parse(input),
      }),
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
