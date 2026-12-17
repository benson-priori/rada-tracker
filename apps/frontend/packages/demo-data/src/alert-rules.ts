import { ApiError } from "@rada/api-client";

type Row = Record<string, unknown>;

const KEYS = new Set(["alertRules", "setAlertRules"]);
const THRESHOLDS = [
  "tracker_silent_minutes",
  "tracker_parked_minutes",
  "tracker_power_lost_volts",
  "idle_factor_pct",
  "idle_min_minutes",
  "idle_min_samples",
  "idle_lookback_days",
  "idle_day_start",
  "idle_day_end",
] as const;

const SEED: Row = {
  version: 1,
  tracker_silent_minutes: 30,
  tracker_parked_minutes: 180,
  tracker_power_lost_volts: 6,
  idle_factor_pct: 200,
  idle_min_minutes: 30,
  idle_min_samples: 10,
  idle_lookback_days: 28,
  idle_day_start: "05:00",
  idle_day_end: "20:00",
  updated_at: "2026-11-24T06:00:00Z",
  updated_by: null,
};

/** The alert rules' thresholds, in memory, answering as the staff route does: the same values are a retry, a change
 * over an older version is refused. */
export function createDemoAlertRules() {
  let current: Row = SEED;
  const set = (body: Row) => {
    const same = THRESHOLDS.every((name) => body[name] === current[name]);
    if (same) {
      return current;
    }
    if (body.expected_version !== current.version) {
      throw new ApiError(409, "rules_stale");
    }
    current = {
      ...current,
      ...Object.fromEntries(THRESHOLDS.map((name) => [name, body[name]])),
      version: Number(current.version) + 1,
      updated_at: new Date().toISOString(),
      updated_by: "00000000-0000-4000-8000-000000000001",
    };

    return current;
  };

  return {
    handles: (key: string) => KEYS.has(key),
    respond: (key: string, body: Row): unknown => (key === "alertRules" ? current : set(body)),
  };
}
