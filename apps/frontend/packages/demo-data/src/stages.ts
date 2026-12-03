import { ApiError } from "@rada/api-client";

type Row = Record<string, unknown>;
type Query = Record<string, unknown>;

const KEYS = new Set([
  "stageSuggestions",
  "stageSuggest",
  "stageSuggestionWithdraw",
  "stageCandidates",
  "staffStageSuggestions",
  "stageSuggestionApprove",
  "stageSuggestionReject",
  "stages",
  "stageCreate",
  "stage",
  "stageUpdate",
  "stageStatus",
  "stageHistory",
  "staffStageCandidates",
  "stageSettings",
  "stageSettingsSet",
]);

const FLEET = "Kawangware Line Partners";
const PERSON = "Sample staff";
/** Sample positions beside the sample fleet's CBD zone, not the real stops'. */
const CATALOGUE = [
  { stop_id: "0001KNC", name: "Kencom", lat: -1.2858, lon: 36.8172 },
  { stop_id: "0002ARC", name: "Archives", lat: -1.2849, lon: 36.8178 },
  { stop_id: "0003KJA", name: "Koja", lat: -1.2836, lon: 36.8165 },
];

function metres(aLat: number, aLon: number, bLat: number, bLon: number): number {
  const rad = Math.PI / 180;
  const dLat = (bLat - aLat) * rad;
  const dLon = (bLon - aLon) * rad;
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin(dLon / 2) ** 2;

  return Math.round(2 * 6_371_000 * Math.asin(Math.sqrt(h)));
}

const now = () => new Date().toISOString();
const text = (value: unknown) => (typeof value === "string" ? value : "");
const page = <T>(rows: readonly T[], query: Query, size: number) => {
  const offset = Number(query.offset ?? 0);
  const limit = Number(query.limit ?? size);

  return { items: rows.slice(offset, offset + limit), total: rows.length };
};

/** Stage names in memory, answering as the API does: a fleet suggests, staff approve, edit, retire and restore. */
export function createDemoStages(zones: () => readonly Row[]) {
  const settings = {
    candidates_within_m: 400,
    radius_default_m: 100,
    updated_at: "2026-12-03T06:00:00Z",
    updated_by_name: null as string | null,
  };
  const stages: Row[] = [
    {
      id: "00000000-0000-4000-8000-000000000a01",
      name: "Kencom",
      aliases: ["Kencom House"],
      lat: -1.2858,
      lon: 36.8172,
      radius_m: 80,
      source: "customer",
      catalogue: null,
      stop_id: null,
      status: "active",
      version: 1,
      created_at: "2026-12-01T08:00:00Z",
      updated_at: "2026-12-01T08:00:00Z",
      updated_by_name: PERSON,
    },
  ];
  const history = new Map<string, Row[]>();
  const suggestions: Row[] = [];
  const record = (stage: Row, change: string, reason: string | null) => {
    const rows = history.get(String(stage.id)) ?? [];
    const { name, aliases, lat, lon, radius_m, status, version } = stage;
    rows.unshift({
      version,
      change,
      name,
      aliases,
      lat,
      lon,
      radius_m,
      status,
      reason,
      tenant_name: change === "approved" ? FLEET : null,
      changed_by_name: PERSON,
      changed_at: now(),
    });
    history.set(String(stage.id), rows);
  };
  record(stages[0] as Row, "created", "Conductors on the Kawangware route");
  const terminus = zones()[0];
  if (terminus) {
    suggestions.push({
      id: "00000000-0000-4000-8000-000000000a51",
      tenant_name: FLEET,
      zone_id: terminus.id,
      zone_name: terminus.name,
      lat: terminus.lat,
      lon: terminus.lon,
      name: "Koja",
      note: "Passengers from Thika Road call this stage Koja",
      status: "open",
      suggested_at: "2026-12-02T07:30:00Z",
      suggested_by_name: "James Kamau",
      decided_at: null,
      decision_note: null,
      stage_id: null,
      stage_name: null,
    });
  }

  const zoneOf = (zoneId: string) => {
    const zone = zones().find((row) => row.id === zoneId);
    if (!zone) {
      throw new ApiError(404, "zone_not_found");
    }

    return zone;
  };
  const stageOf = (stageId: string) => {
    const stage = stages.find((row) => row.id === stageId);
    if (!stage) {
      throw new ApiError(404, "stage_not_found");
    }

    return stage;
  };
  const suggestionOf = (suggestionId: string) => {
    const found = suggestions.find((row) => row.id === suggestionId);
    if (!found) {
      throw new ApiError(404, "suggestion_not_found");
    }

    return found;
  };
  const candidates = (lat: number, lon: number) => {
    const within = settings.candidates_within_m;
    const named = stages
      .filter((stage) => stage.status === "active")
      .map((stage) => ({
        kind: "stage",
        stage_id: stage.id,
        catalogue: null,
        stop_id: null,
        name: stage.name,
        aliases: stage.aliases,
        lat: stage.lat,
        lon: stage.lon,
        distance_m: metres(lat, lon, Number(stage.lat), Number(stage.lon)),
        covers: metres(lat, lon, Number(stage.lat), Number(stage.lon)) <= Number(stage.radius_m),
      }));
    const stops = CATALOGUE.map((stop) => ({
      kind: "catalogue",
      stage_id: null,
      catalogue: "nairobi-2019",
      stop_id: stop.stop_id,
      name: stop.name,
      aliases: [],
      lat: stop.lat,
      lon: stop.lon,
      distance_m: metres(lat, lon, stop.lat, stop.lon),
      covers: false,
    }));
    const near = (rows: Row[]) =>
      rows
        .filter((row) => Number(row.distance_m) <= within)
        .sort((a, b) => Number(a.distance_m) - Number(b.distance_m));

    return { items: [...near(named), ...near(stops)].slice(0, 20) };
  };
  const touch = (stage: Row, change: string, reason: string | null, values: Row) => {
    Object.assign(stage, values, {
      version: Number(stage.version) + 1,
      updated_at: now(),
      updated_by_name: PERSON,
    });
    record(stage, change, reason);

    return stage;
  };
  const decided = (suggestion: Row, status: string, note: unknown, stage: Row | null) =>
    Object.assign(suggestion, {
      status,
      decided_at: now(),
      decision_note: note ?? null,
      stage_id: stage?.id ?? null,
      stage_name: stage?.name ?? null,
    });
  const open = (suggestion: Row) => {
    if (suggestion.status !== "open") {
      throw new ApiError(409, "suggestion_state");
    }
  };

  const handlers: Record<string, (path: string, body: Row, query: Query) => unknown> = {
    stageSuggestions: (_path, _body, query) =>
      page(
        suggestions.filter((row) => !query.status || row.status === query.status),
        query,
        50,
      ),
    stageSuggest(_path, body) {
      const zone = zoneOf(String(body.zone_id));
      const waiting = suggestions.find((row) => row.zone_id === zone.id && row.status === "open");
      if (waiting && waiting.name === body.name) {
        return waiting;
      }
      if (waiting) {
        throw new ApiError(409, "suggestion_open");
      }
      const made = {
        id: crypto.randomUUID(),
        tenant_name: FLEET,
        zone_id: zone.id,
        zone_name: zone.name,
        lat: zone.lat,
        lon: zone.lon,
        name: String(body.name).trim(),
        note: body.note ?? null,
        status: "open",
        suggested_at: now(),
        suggested_by_name: "James Kamau",
        decided_at: null,
        decision_note: null,
        stage_id: null,
        stage_name: null,
      };
      suggestions.unshift(made);

      return made;
    },
    stageSuggestionWithdraw(path) {
      const suggestion = suggestionOf(path.split("/")[3] ?? "");
      if (suggestion.status === "withdrawn") {
        return suggestion;
      }
      open(suggestion);

      return decided(suggestion, "withdrawn", null, null);
    },
    stageCandidates(path) {
      const zone = zoneOf(path.split("/")[3] ?? "");

      return candidates(Number(zone.lat), Number(zone.lon));
    },
    staffStageSuggestions: (_path, _body, query) => {
      const status = text(query.status) || "open";
      const rows = suggestions.filter((row) => row.status === status);

      return page(status === "open" ? [...rows].reverse() : rows, query, 50);
    },
    stageSuggestionApprove(path, body) {
      const suggestion = suggestionOf(path.split("/")[3] ?? "");
      open(suggestion);
      const values = { name: body.name, aliases: body.aliases };
      let stage: Row;
      if (body.stage_id) {
        stage = stageOf(text(body.stage_id));
        if (stage.version !== body.version) {
          throw new ApiError(409, "version_conflict");
        }
        touch(stage, "approved", body.note as string | null, {
          ...values,
          ...(body.radius_m ? { radius_m: body.radius_m } : {}),
        });
      } else {
        stage = {
          id: crypto.randomUUID(),
          ...values,
          lat: suggestion.lat,
          lon: suggestion.lon,
          radius_m: body.radius_m ?? settings.radius_default_m,
          source: "owner",
          catalogue: null,
          stop_id: null,
          status: "active",
          version: 1,
          created_at: now(),
          updated_at: now(),
          updated_by_name: PERSON,
        };
        stages.push(stage);
        record(stage, "approved", (body.note as string | null) ?? null);
      }

      return decided(suggestion, "approved", body.note, stage);
    },
    stageSuggestionReject(path, body) {
      const suggestion = suggestionOf(path.split("/")[3] ?? "");
      open(suggestion);

      return decided(suggestion, "rejected", body.reason, null);
    },
    stages: (_path, _body, query) => {
      const q = text(query.q).toLowerCase();
      const rows = stages
        .filter((row) => !query.status || row.status === query.status)
        .filter(
          (row) =>
            !q ||
            [row.name, ...(row.aliases as string[])].some((name) =>
              String(name).toLowerCase().includes(q),
            ),
        )
        .sort((a, b) => String(a.name).localeCompare(String(b.name)));

      return page(rows, query, 100);
    },
    stageCreate(_path, body) {
      const made = {
        id: crypto.randomUUID(),
        name: body.name,
        aliases: body.aliases,
        lat: body.lat,
        lon: body.lon,
        radius_m: body.radius_m ?? settings.radius_default_m,
        source: body.source,
        catalogue: body.catalogue ?? null,
        stop_id: body.stop_id ?? null,
        status: "active",
        version: 1,
        created_at: now(),
        updated_at: now(),
        updated_by_name: PERSON,
      };
      stages.push(made);
      record(made, "created", String(body.reason));

      return made;
    },
    stage: (path) => stageOf(path.split("/")[3] ?? ""),
    stageUpdate(path, body) {
      const stage = stageOf(path.split("/")[3] ?? "");
      if (stage.status === "retired") {
        throw new ApiError(409, "stage_retired");
      }
      if (stage.version !== body.version) {
        throw new ApiError(409, "version_conflict");
      }
      const { name, aliases, lat, lon, radius_m } = body;

      return touch(stage, "edited", String(body.reason), { name, aliases, lat, lon, radius_m });
    },
    stageStatus(path, body) {
      const stage = stageOf(path.split("/")[3] ?? "");
      if (stage.status === body.status) {
        return stage;
      }
      if (stage.version !== body.version) {
        throw new ApiError(409, "version_conflict");
      }
      const change = body.status === "retired" ? "retired" : "restored";

      return touch(stage, change, String(body.reason), { status: body.status });
    },
    stageHistory: (path) => ({ items: history.get(path.split("/")[3] ?? "") ?? [] }),
    staffStageCandidates: (_path, _body, query) => candidates(Number(query.lat), Number(query.lon)),
    stageSettings: () => settings,
    stageSettingsSet(_path, body) {
      Object.assign(settings, {
        candidates_within_m: body.candidates_within_m,
        radius_default_m: body.radius_default_m,
        updated_at: now(),
        updated_by_name: PERSON,
      });

      return settings;
    },
  };

  return {
    handles: (key: string) => KEYS.has(key),
    respond: (key: string, path: string, body: Row, query: Query): unknown =>
      handlers[key]?.(path, body, query),
  };
}
