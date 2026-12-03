import type { ThresholdsOut } from "@rada/contracts";

export type { ThresholdsHistoryOut, ThresholdsOut, ThresholdsSetOut } from "@rada/contracts";

/** A number, a list of whole hours (the usual-trip bands), or null where the engine allows a check to be off. */
export type ThresholdValue = number | number[] | null;

type ValueKind = "whole" | "decimal" | "hours";

export interface ThresholdSpec {
  readonly name: string;
  readonly group: string;
  readonly label: string;
  readonly unit: string;
  readonly kind: ValueKind;
  /** Left empty, the engine turns this check off. */
  readonly clearable?: boolean;
}

const spec = (
  group: string,
  name: string,
  label: string,
  unit: string,
  kind: ValueKind,
  clearable = false,
): ThresholdSpec => ({ group, name, label, unit, kind, clearable });

/** Every setting the engine has, in the order the screen shows them. Only those a version carries are shown. */
export const THRESHOLD_SPECS: readonly ThresholdSpec[] = [
  spec(
    "Leaving and reaching a stage",
    "zone_debounce_pings",
    "Readings in a row that must agree before a stage change counts",
    "readings",
    "whole",
  ),
  spec(
    "Leaving and reaching a stage",
    "confirm_travel_m",
    "Distance travelled after leaving to confirm a trip, while no route is learned yet",
    "m",
    "decimal",
  ),
  spec(
    "Leaving and reaching a stage",
    "first_checkpoint_window_s",
    "Time after leaving to pass the first checkpoint or travel that distance",
    "seconds",
    "whole",
  ),
  spec(
    "Leaving and reaching a stage",
    "arrive_min_stay_s",
    "Time a vehicle must stay at a terminus before reaching it counts as arriving; 0 arrives on entry",
    "seconds",
    "whole",
  ),
  spec(
    "Leaving and reaching a stage",
    "arrive_stay_m",
    "Distance a vehicle may move at the terminus and still be staying there",
    "m",
    "decimal",
  ),
  spec(
    "Leaving and reaching a stage",
    "edge_m",
    "Distance outside a terminus where a vehicle that stays, then turns back without entering, has arrived; needs the stay above, 0 is off",
    "m",
    "decimal",
  ),
  spec(
    "Stops",
    "stopped_below_kmh",
    "Below this speed the vehicle counts as stopped",
    "km/h",
    "whole",
  ),
  spec("Stops", "stop_min_s", "Shortest stop that is counted", "seconds", "whole"),
  spec(
    "GPS quality",
    "min_sats",
    "Fewest satellites for a reading to be used",
    "satellites",
    "whole",
  ),
  spec(
    "GPS quality",
    "max_hdop",
    "Least precise reading that is used (HDOP); empty turns this check off",
    "HDOP",
    "decimal",
    true,
  ),
  spec(
    "GPS quality",
    "jump_kmh",
    "Speed above which a reading is treated as a jump",
    "km/h",
    "decimal",
  ),
  spec("GPS quality", "jump_min_m", "Shortest distance that can count as a jump", "m", "decimal"),
  spec(
    "GPS quality",
    "max_gap_s",
    "Longest gap between readings before an open trip ends",
    "seconds",
    "whole",
  ),
  spec(
    "Checkpoints",
    "checkpoint_radius_m",
    "How close counts as passing a checkpoint",
    "m",
    "whole",
  ),
  spec(
    "Checkpoints",
    "checkpoint_ratio_completed",
    "Share of a route's checkpoints passed for an arrival to count as complete, not Partial",
    "0 to 1",
    "decimal",
  ),
  spec(
    "Judging a trip",
    "duration_low_factor",
    "Low limit on trip time, as a factor of the usual time",
    "× usual",
    "decimal",
  ),
  spec(
    "Judging a trip",
    "duration_high_factor",
    "High limit on trip time, as a factor of the usual time",
    "× usual",
    "decimal",
  ),
  spec(
    "Judging a trip",
    "km_range_fraction",
    "Allowed difference from the usual distance, as a fraction",
    "fraction",
    "decimal",
  ),
  spec(
    "Judging a trip",
    "timeout_factor",
    "An open trip times out after this factor of its usual time",
    "× usual",
    "decimal",
  ),
  spec(
    "Judging a trip",
    "timeout_fallback_s",
    "Timeout for an open trip that has no usual time",
    "seconds",
    "whole",
  ),
  spec(
    "Stage loops",
    "loop_max_m",
    "Farthest a run can go from its stage and still be a stage loop",
    "m",
    "decimal",
  ),
  spec(
    "Stage loops",
    "loop_merge_s",
    "A next loop from the same stage within this time is joined to it",
    "seconds",
    "whole",
  ),
  spec(
    "Yard moves",
    "park_radius_m",
    "Farthest a vehicle can park from the stage it left and still be a yard move, not a trip; 0 is off",
    "m",
    "decimal",
  ),
  spec(
    "Usual trip",
    "norm_band_hours",
    "Hours the day is split at for the usual trip",
    "hours, 0 to 23",
    "hours",
  ),
  spec(
    "Usual trip",
    "norm_min_trips",
    "Fewest trips before a usual trip is shown",
    "trips",
    "whole",
  ),
];

export function shownThresholds(version: ThresholdsOut): ThresholdSpec[] {
  return THRESHOLD_SPECS.filter((item) => item.name in version);
}

export function thresholdValue(version: ThresholdsOut, name: string): ThresholdValue {
  const value: unknown = (version as Record<string, unknown>)[name];

  return Array.isArray(value) || typeof value === "number" ? (value as ThresholdValue) : null;
}

export function formatThreshold(value: ThresholdValue): string {
  if (value === null) {
    return "Off";
  }

  return Array.isArray(value) ? value.join(", ") : String(value);
}

export type ParsedThreshold = { ok: true; value: ThresholdValue } | { ok: false; message: string };

/** Reads what was typed into a value of the right shape. The engine still checks ranges and fit on save. */
export function parseThreshold(item: ThresholdSpec, text: string): ParsedThreshold {
  const trimmed = text.trim();
  if (trimmed === "") {
    return item.clearable
      ? { ok: true, value: null }
      : { ok: false, message: `${item.label}: enter a value.` };
  }
  if (item.kind === "hours") {
    const hours = trimmed.split(",").map((part) => Number(part.trim()));
    const valid =
      hours.length <= 8 &&
      hours.every(
        (hour, at) =>
          Number.isInteger(hour) && hour >= 0 && hour <= 23 && hour > (hours[at - 1] ?? -1),
      );

    return valid
      ? { ok: true, value: hours }
      : {
          ok: false,
          message: `${item.label}: up to 8 whole hours from 0 to 23, smallest first, separated by commas.`,
        };
  }
  const value = Number(trimmed);
  if (!Number.isFinite(value) || (item.kind === "whole" && !Number.isInteger(value))) {
    return {
      ok: false,
      message: `${item.label}: enter ${item.kind === "whole" ? "a whole number" : "a number"}.`,
    };
  }

  return { ok: true, value };
}

const same = (a: ThresholdValue, b: ThresholdValue) =>
  Array.isArray(a) && Array.isArray(b)
    ? a.length === b.length && a.every((value, at) => value === b[at])
    : a === b;

/** The settings whose typed value differs from the version in force; only these are sent. */
export function thresholdChanges(
  version: ThresholdsOut,
  drafts: Readonly<Record<string, string>>,
): { changes: Record<string, ThresholdValue>; problems: string[] } {
  const changes: Record<string, ThresholdValue> = {};
  const problems: string[] = [];
  for (const item of shownThresholds(version)) {
    const text = drafts[item.name];
    if (text === undefined) {
      continue;
    }
    const parsed = parseThreshold(item, text);
    if (!parsed.ok) {
      problems.push(parsed.message);
    } else if (!same(parsed.value, thresholdValue(version, item.name))) {
      changes[item.name] = parsed.value;
    }
  }

  return { changes, problems };
}

/** Plain words for the engine's refusals of a change; null for any other error. */
export function thresholdRefusal(code: string | null): string | null {
  if (code === "thresholds_stale") {
    return "Someone saved a newer version while you were editing. The settings in force are shown again; check them and make your change once more.";
  }
  if (code === "thresholds_invalid") {
    return "The engine refused this change: a value is out of its allowed range or does not fit with the others. Nothing was saved.";
  }

  return null;
}
