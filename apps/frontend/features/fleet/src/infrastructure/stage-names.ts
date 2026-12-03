import type { ApiTransport } from "@rada/api-client";
import {
  numberedPage,
  operationPath,
  StageApproveInSchema,
  StageCandidatesOutSchema,
  StageCreateInSchema,
  StageHistoryOutSchema,
  StageOutSchema,
  StageRejectInSchema,
  StageSettingsInSchema,
  StageSettingsOutSchema,
  StagesOutSchema,
  StageStatusInSchema,
  StageSuggestInSchema,
  StageSuggestionOutSchema,
  StageSuggestionsOutSchema,
  StageUpdateInSchema,
} from "@rada/contracts";
import { z } from "zod";

import type {
  StageNamesGateway,
  StagePage,
  StageSuggestionsGateway,
  SuggestionPage,
} from "../application/ports/stage-names";

const id = (value: string) => z.guid().parse(value);
const aborts = (signal?: AbortSignal) => (signal ? { signal } : {});

function suggestionQuery(params: SuggestionPage) {
  return {
    limit: params.limit ?? 50,
    ...(params.offset ? { offset: params.offset } : {}),
    ...(params.status ? { status: params.status } : {}),
  };
}

function stageQuery(params: StagePage) {
  return {
    limit: params.limit ?? 50,
    ...(params.offset ? { offset: params.offset } : {}),
    ...(params.q ? { q: params.q } : {}),
    ...(params.status ? { status: params.status } : {}),
    ...(params.near ? { near_lat: params.near.lat, near_lon: params.near.lon } : {}),
    ...(params.near && params.withinM ? { within_m: params.withinM } : {}),
  };
}

export function createStageSuggestions(http: ApiTransport): StageSuggestionsGateway {
  return {
    async list(params = {}, signal) {
      const found = await http.request(
        operationPath("stageSuggestions"),
        StageSuggestionsOutSchema,
        { query: suggestionQuery(params), ...aborts(signal) },
      );

      return numberedPage(found.items, found.total);
    },
    candidates: (zoneId, signal) =>
      http.request(
        operationPath("stageCandidates", { zoneId: id(zoneId) }),
        StageCandidatesOutSchema,
        aborts(signal),
      ),
    suggest: (zoneId, name, note) =>
      http.request(operationPath("stageSuggest"), StageSuggestionOutSchema, {
        method: "POST",
        body: StageSuggestInSchema.parse({ zone_id: zoneId, name: name.trim(), note }),
      }),
    withdraw: (suggestionId) =>
      http.request(
        operationPath("stageSuggestionWithdraw", { suggestionId: id(suggestionId) }),
        StageSuggestionOutSchema,
        { method: "POST", body: {} },
      ),
  };
}

export function createStageNames(http: ApiTransport): StageNamesGateway {
  return {
    async queue(params = {}, signal) {
      const found = await http.request(
        operationPath("staffStageSuggestions"),
        StageSuggestionsOutSchema,
        { query: suggestionQuery(params), ...aborts(signal) },
      );

      return numberedPage(found.items, found.total);
    },
    approve: (suggestionId, input) =>
      http.request(
        operationPath("stageSuggestionApprove", { suggestionId: id(suggestionId) }),
        StageSuggestionOutSchema,
        { method: "POST", body: StageApproveInSchema.parse(input) },
      ),
    reject: (suggestionId, reason) =>
      http.request(
        operationPath("stageSuggestionReject", { suggestionId: id(suggestionId) }),
        StageSuggestionOutSchema,
        { method: "POST", body: StageRejectInSchema.parse({ reason: reason.trim() }) },
      ),
    async list(params = {}, signal) {
      const found = await http.request(operationPath("stages"), StagesOutSchema, {
        query: stageQuery(params),
        ...aborts(signal),
      });

      return numberedPage(found.items, found.total);
    },
    get: (stageId, signal) =>
      http.request(
        operationPath("stage", { stageId: id(stageId) }),
        StageOutSchema,
        aborts(signal),
      ),
    create: (input) =>
      http.request(operationPath("stageCreate"), StageOutSchema, {
        method: "POST",
        body: StageCreateInSchema.parse(input),
      }),
    update: (stageId, input) =>
      http.request(operationPath("stageUpdate", { stageId: id(stageId) }), StageOutSchema, {
        method: "PUT",
        body: StageUpdateInSchema.parse(input),
      }),
    setStatus: (stageId, input) =>
      http.request(operationPath("stageStatus", { stageId: id(stageId) }), StageOutSchema, {
        method: "POST",
        body: StageStatusInSchema.parse(input),
      }),
    history: (stageId, signal) =>
      http.request(
        operationPath("stageHistory", { stageId: id(stageId) }),
        StageHistoryOutSchema,
        aborts(signal),
      ),
    candidates: (lat, lon, signal) =>
      http.request(operationPath("staffStageCandidates"), StageCandidatesOutSchema, {
        query: { lat, lon },
        ...aborts(signal),
      }),
    settings: (signal) =>
      http.request(operationPath("stageSettings"), StageSettingsOutSchema, aborts(signal)),
    setSettings: (input) =>
      http.request(operationPath("stageSettingsSet"), StageSettingsOutSchema, {
        method: "PUT",
        body: StageSettingsInSchema.parse(input),
      }),
  };
}
