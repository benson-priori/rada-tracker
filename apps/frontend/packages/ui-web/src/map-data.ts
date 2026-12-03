import type { PositionOut } from "@rada/contracts";

export type MarkerState = "moving" | "stopped" | "stale" | "unverified";

export interface MapZone {
  id?: string;
  name: string;
  lat: number;
  lon: number;
  radius_m: number;
  main: boolean;
}

export type ZoneKind = "zone" | "main" | "draft";

type Ring = [number, number][];
interface Feature<G, P> {
  type: "Feature";
  geometry: G;
  properties: P;
}

export interface FeatureCollection<G, P> {
  type: "FeatureCollection";
  features: Feature<G, P>[];
}
export interface MarkerProperties {
  vehicle_id: string;
  plate: string;
  state: MarkerState;
}
export interface ZoneProperties {
  id: string;
  name: string;
  kind: ZoneKind;
  selected: boolean;
}

export const MARKER_STYLE: Record<MarkerState, { label: string; fill: string; stroke: string }> = {
  moving: { label: "Moving", fill: "#16794a", stroke: "#ffffff" },
  stopped: { label: "Stopped", fill: "#0e1a24", stroke: "#ffffff" },
  stale: { label: "Not current", fill: "#7b878d", stroke: "#ffffff" },
  unverified: { label: "Unverified position", fill: "#ffffff", stroke: "#c2410c" },
};

export const ZONE_STYLE = {
  fill: "#2563eb",
  line: "#2563eb",
  draft: "#b7791f",
  selected: "#c2410c",
} as const;

export interface MapCheckpoint {
  idx: number;
  lat: number;
  lon: number;
  passed_at: string | null;
  counted: boolean;
}

export type CheckpointState = "counted" | "unordered" | "missed";

export interface CheckpointProperties {
  number: string;
  state: CheckpointState;
}

export const CHECKPOINT_STYLE: Record<
  CheckpointState,
  { label: string; fill: string; stroke: string; text: string }
> = {
  counted: { label: "Checkpoint passed", fill: "#16794a", stroke: "#ffffff", text: "#ffffff" },
  unordered: { label: "Passed out of order", fill: "#ffffff", stroke: "#16794a", text: "#0e1a24" },
  missed: { label: "Checkpoint missed", fill: "#ffffff", stroke: "#b91c1c", text: "#b91c1c" },
};

export function checkpointState(checkpoint: MapCheckpoint): CheckpointState {
  if (checkpoint.counted) {
    return "counted";
  }

  return checkpoint.passed_at === null ? "missed" : "unordered";
}

export function checkpointFeatures(
  checkpoints: readonly MapCheckpoint[],
): FeatureCollection<{ type: "Point"; coordinates: [number, number] }, CheckpointProperties> {
  return {
    type: "FeatureCollection",
    features: [...checkpoints]
      .sort((a, b) => a.idx - b.idx)
      .flatMap((checkpoint) =>
        onEarth(checkpoint.lat, checkpoint.lon)
          ? [
              {
                type: "Feature" as const,
                geometry: {
                  type: "Point" as const,
                  coordinates: [checkpoint.lon, checkpoint.lat] as [number, number],
                },
                properties: {
                  number: String(checkpoint.idx),
                  state: checkpointState(checkpoint),
                },
              },
            ]
          : [],
      ),
  };
}

const EARTH_RADIUS_M = 6_371_008.8;
const RING_STEPS = 64;

export function markerState(
  position: Pick<PositionOut, "quarantined" | "stale" | "online" | "moving">,
): MarkerState {
  if (position.quarantined) {
    return "unverified";
  }
  if (position.stale || !position.online) {
    return "stale";
  }

  return position.moving ? "moving" : "stopped";
}

function onEarth(lat: number | null, lon: number | null): boolean {
  return (
    lat !== null &&
    lon !== null &&
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    Math.abs(lat) <= 90 &&
    Math.abs(lon) <= 180
  );
}

export function markerFeatures(
  positions: readonly PositionOut[],
): FeatureCollection<{ type: "Point"; coordinates: [number, number] }, MarkerProperties> {
  return {
    type: "FeatureCollection",
    features: positions.flatMap((position) =>
      onEarth(position.lat, position.lon)
        ? [
            {
              type: "Feature" as const,
              geometry: {
                type: "Point" as const,
                coordinates: [position.lon ?? 0, position.lat ?? 0] as [number, number],
              },
              properties: {
                vehicle_id: position.vehicle_id,
                plate: position.plate,
                state: markerState(position),
              },
            },
          ]
        : [],
    ),
  };
}

/** A closed [lon, lat] ring of the circle `radiusM` metres around the centre, on a spherical earth. */
export function zoneRing(lat: number, lon: number, radiusM: number, steps = RING_STEPS): Ring {
  const toRad = Math.PI / 180;
  const phi = lat * toRad;
  const lambda = lon * toRad;
  const delta = radiusM / EARTH_RADIUS_M;
  const ring: Ring = [];
  for (let step = 0; step < steps; step += 1) {
    const theta = (2 * Math.PI * step) / steps;
    const phi2 = Math.asin(
      Math.sin(phi) * Math.cos(delta) + Math.cos(phi) * Math.sin(delta) * Math.cos(theta),
    );
    const lambda2 =
      lambda +
      Math.atan2(
        Math.sin(theta) * Math.sin(delta) * Math.cos(phi),
        Math.cos(delta) - Math.sin(phi) * Math.sin(phi2),
      );
    ring.push([((lambda2 / toRad + 540) % 360) - 180, phi2 / toRad]);
  }
  ring.push(ring[0] ?? [lon, lat]);

  return ring;
}

export function zoneFeatures(
  zones: readonly MapZone[],
  draftZones: readonly MapZone[] = [],
  selectedZoneId: string | null = null,
): FeatureCollection<{ type: "Polygon"; coordinates: Ring[] }, ZoneProperties> {
  const feature = (zone: MapZone, kind: ZoneKind) => ({
    type: "Feature" as const,
    geometry: {
      type: "Polygon" as const,
      coordinates: [zoneRing(zone.lat, zone.lon, zone.radius_m)],
    },
    properties: {
      id: zone.id ?? "",
      name: zone.name,
      kind,
      selected: zone.id !== undefined && zone.id === selectedZoneId,
    },
  });
  const valid = (zone: MapZone) => onEarth(zone.lat, zone.lon) && zone.radius_m > 0;

  return {
    type: "FeatureCollection",
    features: [
      ...zones.filter(valid).map((zone) => feature(zone, zone.main ? "main" : "zone")),
      ...draftZones.filter(valid).map((zone) => feature(zone, "draft")),
    ],
  };
}

export interface StageProperties {
  id: string;
  name: string;
}

/** One point per published zone: the stages the tenant's fleet serves, never the OSM stop catalogue. */
export function stageFeatures(
  zones: readonly MapZone[],
): FeatureCollection<{ type: "Point"; coordinates: [number, number] }, StageProperties> {
  return {
    type: "FeatureCollection",
    features: zones
      .filter((zone) => onEarth(zone.lat, zone.lon))
      .map((zone) => ({
        type: "Feature" as const,
        geometry: { type: "Point" as const, coordinates: [zone.lon, zone.lat] as [number, number] },
        properties: { id: zone.id ?? "", name: zone.name },
      })),
  };
}

/** [[west, south], [east, north]] around every marker and circle, or null when there is nothing to frame. */
export function mapBounds(
  markers: ReturnType<typeof markerFeatures>,
  zones: ReturnType<typeof zoneFeatures>,
  checkpoints: ReturnType<typeof checkpointFeatures> = { type: "FeatureCollection", features: [] },
): [[number, number], [number, number]] | null {
  const points = [
    ...markers.features.map((item) => item.geometry.coordinates),
    ...checkpoints.features.map((item) => item.geometry.coordinates),
    ...zones.features.flatMap((item) => item.geometry.coordinates[0] ?? []),
  ];
  if (!points.length) {
    return null;
  }
  const lons = points.map(([lon]) => lon);
  const lats = points.map(([, lat]) => lat);

  return [
    [Math.min(...lons), Math.min(...lats)],
    [Math.max(...lons), Math.max(...lats)],
  ];
}

/** The font stack the style's own labels use, so plate labels never ask the glyph host for a font it lacks. */
export function styleFont(layers: readonly { layout?: unknown }[]): string[] | null {
  for (const layer of layers) {
    const font: unknown =
      layer.layout && typeof layer.layout === "object"
        ? Reflect.get(layer.layout, "text-font")
        : undefined;
    if (Array.isArray(font) && font.length && font.every((item) => typeof item === "string")) {
      return font;
    }
  }

  return null;
}

export function popupLines(position: PositionOut): string[] {
  const state = markerState(position);

  return [
    position.plate,
    MARKER_STYLE[state].label,
    position.zone_name ?? "Outside named zones",
    ...(state === "moving" && position.speed !== null ? [`${position.speed} km/h`] : []),
  ];
}
