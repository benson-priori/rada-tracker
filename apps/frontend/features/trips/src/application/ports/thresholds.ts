/**
 * The trip engine's thresholds, kept as numbered versions by the office. A change makes a new version from the one in
 * force; trips already built keep the version they were built with.
 */
import type {
  ThresholdsHistoryOut,
  ThresholdsSetOut,
  ThresholdValue,
} from "../../domain/thresholds";

export interface EngineThresholdsGateway {
  /** Versions newest first; `before` pages to older ones. */
  list(before: number | null, signal?: AbortSignal): Promise<ThresholdsHistoryOut>;
  /** Saves only the named settings over `expectedVersion`; a newer version in between is refused. */
  set(
    expectedVersion: number,
    changes: Readonly<Record<string, ThresholdValue>>,
    note: string | null,
  ): Promise<ThresholdsSetOut>;
}
