import type {
  ListParams,
  Page,
  StageApproveIn,
  StageCandidatesOut,
  StageCreateIn,
  StageHistoryOut,
  StageOut,
  StageSettingsIn,
  StageSettingsOut,
  StageStatusIn,
  StageSuggestionOut,
  StageUpdateIn,
} from "@rada/contracts";

import type { StageStatus, SuggestionStatus } from "../../domain/stage-names";

export type SuggestionPage = Omit<ListParams, "status"> & { status?: SuggestionStatus };
export type StagePage = Omit<ListParams, "status"> & {
  status?: StageStatus;
  near?: { lat: number; lon: number };
  withinM?: number;
};

/** A fleet's suggestions of the names passengers use. The API checks `zones_edit`, an unscoped membership and the
 * fleet on every call; nobody outside the fleet sees a suggestion until Rada approves it. */
export interface StageSuggestionsGateway {
  list(params?: SuggestionPage, signal?: AbortSignal): Promise<Page<StageSuggestionOut>>;
  /** Approved stages, then 2019 catalogue stops, near one of the fleet's published zones. */
  candidates(zoneId: string, signal?: AbortSignal): Promise<StageCandidatesOut>;
  suggest(zoneId: string, name: string, note: string | null): Promise<StageSuggestionOut>;
  withdraw(suggestionId: string): Promise<StageSuggestionOut>;
}

/** The office's stage names, behind `stage_catalogue`; the settings take `platform_settings` and a step-up. Every
 * stage write carries the version it was read at, so a stale one is refused, never applied. */
export interface StageNamesGateway {
  queue(params?: SuggestionPage, signal?: AbortSignal): Promise<Page<StageSuggestionOut>>;
  approve(suggestionId: string, input: StageApproveIn): Promise<StageSuggestionOut>;
  reject(suggestionId: string, reason: string): Promise<StageSuggestionOut>;
  list(params?: StagePage, signal?: AbortSignal): Promise<Page<StageOut>>;
  get(stageId: string, signal?: AbortSignal): Promise<StageOut>;
  create(input: StageCreateIn): Promise<StageOut>;
  update(stageId: string, input: StageUpdateIn): Promise<StageOut>;
  setStatus(stageId: string, input: StageStatusIn): Promise<StageOut>;
  history(stageId: string, signal?: AbortSignal): Promise<StageHistoryOut>;
  candidates(lat: number, lon: number, signal?: AbortSignal): Promise<StageCandidatesOut>;
  settings(signal?: AbortSignal): Promise<StageSettingsOut>;
  setSettings(input: StageSettingsIn): Promise<StageSettingsOut>;
}
