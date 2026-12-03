import { ApiError } from "@rada/api-client";

type Row = Record<string, unknown>;
type Query = Record<string, unknown>;

const KEYS = new Set(["engineThresholds", "engineThresholdsSet"]);

const SEED: Row = {
  version: 1,
  zone_debounce_pings: 2,
  stopped_below_kmh: 5,
  first_checkpoint_window_s: 600,
  confirm_travel_m: 1000,
  timeout_fallback_s: 10800,
  min_sats: 4,
  max_hdop: null,
  jump_kmh: 180,
  jump_min_m: 200,
  max_gap_s: 1800,
  stop_min_s: 20,
  checkpoint_radius_m: 100,
  checkpoint_ratio_completed: 0.8,
  duration_low_factor: 0.6,
  duration_high_factor: 2,
  km_range_fraction: 0.2,
  timeout_factor: 2,
  loop_max_m: 1500,
  loop_merge_s: 900,
  norm_band_hours: [5, 10, 16, 20],
  norm_min_trips: 5,
  arrive_min_stay_s: 0,
  arrive_stay_m: 50,
  park_radius_m: 0,
  edge_m: 0,
  note: "starting values from the state-machine study",
  created_by: null,
  created_at: "2026-11-01T06:00:00Z",
};

/** The trip engine's versioned settings, in memory, answering as the staff routes do: newest first, a change over
 * the version read, and a stale change refused. */
export function createDemoThresholds() {
  const versions: Row[] = [SEED];
  const newest = () => versions[versions.length - 1] as Row;

  const list = (query: Query) => {
    const before = query.before === undefined ? Infinity : Number(query.before);
    const limit = query.limit === undefined ? 20 : Number(query.limit);
    const older = [...versions].reverse().filter((row) => Number(row.version) < before);
    const items = older.slice(0, limit);

    return {
      items,
      next_before: older.length > limit ? (items[items.length - 1]?.version ?? null) : null,
    };
  };
  const set = (body: Row) => {
    const current = newest();
    if (body.expected_version !== current.version) {
      throw new ApiError(409, "thresholds_stale");
    }
    const changes = body.changes as Row;
    const changed = Object.entries(changes).some(
      ([name, value]) => JSON.stringify(current[name]) !== JSON.stringify(value),
    );
    if (!changed) {
      return { version: current.version, changed: false };
    }
    const version = Number(current.version) + 1;
    versions.push({
      ...current,
      ...changes,
      version,
      note: body.note ?? null,
      created_by: "00000000-0000-4000-8000-000000000001",
      created_at: new Date().toISOString(),
    });

    return { version, changed: true };
  };

  return {
    handles: (key: string) => KEYS.has(key),
    respond: (key: string, body: Row, query: Query): unknown =>
      key === "engineThresholds" ? list(query) : set(body),
  };
}
