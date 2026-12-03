import { ApiError } from "@rada/api-client";

const KINDS = ["loop", "garage", "car_wash", "fuel", "positioning"] as const;

type Kind = (typeof KINDS)[number];
type Layer = Partial<Record<Kind, boolean>>;
type Row = Record<string, unknown>;
type Query = Record<string, unknown>;

const KEYS = new Set([
  "noiseRuns",
  "noiseVisibility",
  "noiseVisibilitySet",
  "noisePlatform",
  "noisePlatformSet",
  "noiseFleet",
  "noiseFleetSet",
]);

const RUNS: readonly {
  kind: Kind;
  place: string;
  from: string;
  to: string;
  loops: number;
  distance_m: number;
}[] = [
  { kind: "fuel", place: "Demo Fuel Stop", from: "15:10", to: "15:25", loops: 0, distance_m: 900 },
  { kind: "car_wash", place: "Demo Wash", from: "13:05", to: "13:40", loops: 0, distance_m: 1400 },
  { kind: "garage", place: "Demo Garage", from: "10:30", to: "11:50", loops: 0, distance_m: 2100 },
  { kind: "loop", place: "Demo Stage", from: "08:15", to: "08:50", loops: 3, distance_m: 6200 },
];

/** The three visibility layers, in memory, answering as the API does: owner over fleet over platform. */
export function createDemoNoise() {
  const platform: Layer = {};
  const owner: Layer = {};
  const fleets = new Map<string, Layer>();

  const fleetLayer = (tenantId: string) => {
    const layer = fleets.get(tenantId) ?? {};
    fleets.set(tenantId, layer);

    return layer;
  };
  const write = (layer: Layer, body: Row) => {
    const kind = body.kind as Kind;
    if (body.shown === null) {
      delete layer[kind];
    } else {
      layer[kind] = body.shown === true;
    }
  };
  const inForce = (kind: Kind, fleet: Layer = {}) =>
    owner[kind] ?? fleet[kind] ?? platform[kind] ?? false;
  const visibility = () => ({
    items: KINDS.map((kind) => ({
      kind,
      shown: inForce(kind),
      owner: owner[kind] ?? null,
    })),
  });
  const platformLayers = () => ({
    items: KINDS.map((kind) => ({
      kind,
      platform: platform[kind] ?? false,
      fleet: null,
      owner: null,
      shown: platform[kind] ?? false,
    })),
  });
  const fleetLayers = (tenantId: string) => {
    const fleet = fleetLayer(tenantId);

    return {
      items: KINDS.map((kind) => ({
        kind,
        platform: platform[kind] ?? false,
        fleet: fleet[kind] ?? null,
        owner: owner[kind] ?? null,
        shown: inForce(kind, fleet),
      })),
    };
  };
  const runs = (query: Query) => ({
    vehicle_id: query.vehicle_id,
    items: RUNS.filter((run) => inForce(run.kind)).map((run) => ({
      kind: run.kind,
      place: run.place,
      started_at: `${String(query.day)}T${run.from}:00+03:00`,
      ended_at: `${String(query.day)}T${run.to}:00+03:00`,
      loops: run.loops,
      distance_m: run.distance_m,
    })),
  });
  const tenantIn = (path: string) => {
    const tenantId = path.split("/")[4];
    if (!tenantId) {
      throw new ApiError(404, "tenant_not_found");
    }

    return tenantId;
  };

  return {
    handles: (key: string) => KEYS.has(key),
    respond(key: string, path: string, body: Row, query: Query): unknown {
      switch (key) {
        case "noiseRuns":
          return runs(query);
        case "noiseVisibility":
          return visibility();
        case "noiseVisibilitySet":
          write(owner, body);

          return visibility();
        case "noisePlatform":
          return platformLayers();
        case "noisePlatformSet":
          write(platform, body);

          return platformLayers();
        case "noiseFleet":
          return fleetLayers(tenantIn(path));
        default:
          write(fleetLayer(tenantIn(path)), body);

          return fleetLayers(tenantIn(path));
      }
    },
  };
}
