"use client";

import "maplibre-gl/dist/maplibre-gl.css";

import type { PositionOut } from "@rada/contracts";
import type {
  ExpressionSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  MapMouseEvent,
} from "maplibre-gl";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";

import {
  CHECKPOINT_STYLE,
  checkpointFeatures,
  type CheckpointState,
  mapBounds,
  type MapCheckpoint,
  type MapZone,
  MARKER_STYLE,
  markerFeatures,
  type MarkerState,
  popupLines,
  stageFeatures,
  styleFont,
  ZONE_STYLE,
  zoneFeatures,
} from "./map-data";

export type { MapCheckpoint, MapZone } from "./map-data";

/** Each web app serves MapLibre's worker from its own origin (`tooling/copy-map-worker.mjs`), so `worker-src 'self'` holds. */
export const MAP_WORKER_PATH = "/maplibre-gl-worker.mjs";

/** Each web app serves the basemap style itself, with the OpenStreetMap shops and bus stops removed. */
export const MAP_STYLE_PATH = "/api/map-style";

const MARKERS = "rada-markers";
const ZONES = "rada-zones";
const CHECKPOINTS = "rada-checkpoints";
const STAGES = "rada-stages";
const STAGE_CLUSTER = "rada-stage-cluster";
const MARKER_LAYER = "rada-marker";
const ZONE_FILL = "rada-zone-fill";
const NONE: readonly never[] = [];
const EMPTY = { type: "FeatureCollection" as const, features: [] };

export interface LiveMapProps {
  label: string;
  positions?: readonly PositionOut[] | undefined;
  zones?: readonly MapZone[] | undefined;
  draftZones?: readonly MapZone[] | undefined;
  checkpoints?: readonly MapCheckpoint[] | undefined;
  selectedZoneId?: string | null | undefined;
  onPick?: ((point: { lat: number; lon: number }) => void) | undefined;
  onSelectZone?: ((zoneId: string) => void) | undefined;
  fallback: ReactNode;
}

const byState = (key: "fill" | "stroke") =>
  [
    "match",
    ["get", "state"],
    ...Object.entries(MARKER_STYLE).flatMap(([state, style]) => [state, style[key]]),
    MARKER_STYLE.stale[key],
  ] as unknown as ExpressionSpecification;
const byCheckpoint = (key: "fill" | "stroke" | "text") =>
  [
    "match",
    ["get", "state"],
    ...Object.entries(CHECKPOINT_STYLE).flatMap(([state, style]) => [state, style[key]]),
    CHECKPOINT_STYLE.missed[key],
  ] as unknown as ExpressionSpecification;
const isDraft: ExpressionSpecification = ["==", ["get", "kind"], "draft"];

function addLayers(map: MapLibreMap) {
  map.addSource(ZONES, { type: "geojson", data: EMPTY });
  map.addSource(MARKERS, { type: "geojson", data: EMPTY });
  map.addSource(CHECKPOINTS, { type: "geojson", data: EMPTY });
  map.addSource(STAGES, {
    type: "geojson",
    data: EMPTY,
    cluster: true,
    clusterRadius: 40,
    clusterMaxZoom: 13,
  });
  map.addLayer({
    id: ZONE_FILL,
    type: "fill",
    source: ZONES,
    paint: {
      "fill-color": ["case", isDraft, ZONE_STYLE.draft, ZONE_STYLE.fill],
      "fill-opacity": ["case", ["get", "selected"], 0.24, 0.1],
    },
  });
  for (const draft of [false, true]) {
    map.addLayer({
      id: draft ? "rada-zone-draft" : "rada-zone-line",
      type: "line",
      source: ZONES,
      filter: draft ? isDraft : ["!", isDraft],
      paint: {
        "line-color": [
          "case",
          ["get", "selected"],
          ZONE_STYLE.selected,
          draft ? ZONE_STYLE.draft : ZONE_STYLE.line,
        ],
        "line-width": ["case", ["get", "selected"], 3, ["==", ["get", "kind"], "main"], 2.5, 1.5],
        ...(draft ? { "line-dasharray": [2, 1.5] } : {}),
      },
    });
  }
  map.addLayer({
    id: STAGE_CLUSTER,
    type: "circle",
    source: STAGES,
    filter: ["has", "point_count"],
    paint: {
      "circle-radius": ["step", ["get", "point_count"], 14, 5, 18, 15, 22],
      "circle-color": ZONE_STYLE.fill,
      "circle-opacity": 0.85,
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 2,
    },
  });
  map.addLayer({
    id: "rada-stage-point",
    type: "circle",
    source: STAGES,
    filter: ["!", ["has", "point_count"]],
    paint: {
      "circle-radius": 5,
      "circle-color": ZONE_STYLE.fill,
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 2,
    },
  });
  map.addLayer({
    id: "rada-checkpoint",
    type: "circle",
    source: CHECKPOINTS,
    paint: {
      "circle-radius": 9,
      "circle-color": byCheckpoint("fill"),
      "circle-stroke-color": byCheckpoint("stroke"),
      "circle-stroke-width": ["case", ["==", ["get", "state"], "counted"], 2, 3],
    },
  });
  map.addLayer({
    id: MARKER_LAYER,
    type: "circle",
    source: MARKERS,
    paint: {
      "circle-radius": 8,
      "circle-color": byState("fill"),
      "circle-stroke-color": byState("stroke"),
      "circle-stroke-width": ["case", ["==", ["get", "state"], "unverified"], 3, 2],
    },
  });
  const font = styleFont(map.getStyle().layers);
  if (font) {
    map.addLayer({
      id: "rada-stage-cluster-count",
      type: "symbol",
      source: STAGES,
      filter: ["has", "point_count"],
      layout: {
        "text-field": ["get", "point_count_abbreviated"],
        "text-font": font,
        "text-size": 12,
        "text-allow-overlap": true,
      },
      paint: { "text-color": "#ffffff" },
    });
    map.addLayer({
      id: "rada-stage-name",
      type: "symbol",
      source: STAGES,
      minzoom: 12,
      filter: ["!", ["has", "point_count"]],
      layout: {
        "text-field": ["get", "name"],
        "text-font": font,
        "text-size": 12,
        "text-offset": [0, -1],
        "text-anchor": "bottom",
        "text-optional": true,
      },
      paint: {
        "text-color": "#0e1a24",
        "text-halo-color": "#ffffff",
        "text-halo-width": 1.5,
      },
    });
    map.addLayer({
      id: "rada-checkpoint-number",
      type: "symbol",
      source: CHECKPOINTS,
      layout: {
        "text-field": ["get", "number"],
        "text-font": font,
        "text-size": 11,
        "text-allow-overlap": true,
      },
      paint: { "text-color": byCheckpoint("text") },
    });
    map.addLayer({
      id: "rada-marker-label",
      type: "symbol",
      source: MARKERS,
      layout: {
        "text-field": ["get", "plate"],
        "text-font": font,
        "text-size": 11,
        "text-offset": [0, 1.3],
        "text-anchor": "top",
      },
      paint: {
        "text-color": "#0e1a24",
        "text-halo-color": "#ffffff",
        "text-halo-width": 1.5,
      },
    });
  }
}

function popupContent(lines: readonly string[]): HTMLElement {
  const box = document.createElement("div");
  box.className = "live-map-popup";
  lines.forEach((line, index) => {
    const item = document.createElement(index === 0 ? "strong" : "span");
    item.textContent = line;
    box.append(item);
  });

  return box;
}

/**
 * The owner's live map: vehicles from `/live/positions`, published zones and a draft set as true-metre circles.
 * Falls back to `fallback` when the style, the worker or WebGL fails before the first frame.
 */
export function LiveMap({
  label,
  positions = NONE,
  zones = NONE,
  draftZones = NONE,
  checkpoints = NONE,
  selectedZoneId = null,
  onPick,
  onSelectZone,
  fallback,
}: LiveMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const framed = useRef(false);
  const latest = useRef({ positions, onPick, onSelectZone });
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    latest.current = { positions, onPick, onSelectZone };
  }, [positions, onPick, onSelectZone]);
  useEffect(() => {
    let cancelled = false;
    let instance: MapLibreMap | undefined;
    const fail = () => {
      instance?.remove();
      instance = undefined;
      map.current = null;
      setFailed(true);
    };
    void import("maplibre-gl").then(
      (maplibre) => {
        if (cancelled || !container.current) {
          return;
        }
        maplibre.setWorkerUrl(`${MAP_WORKER_PATH}?v=${maplibre.getVersion()}`);
        try {
          instance = new maplibre.Map({
            container: container.current,
            style: MAP_STYLE_PATH,
            attributionControl: { compact: true },
            dragRotate: false,
            pitchWithRotate: false,
          });
        } catch {
          fail();

          return;
        }
        const created = instance;
        created.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");
        created.on("error", () => {
          if (!map.current) {
            fail();
          }
        });
        created.on("load", () => {
          addLayers(created);
          map.current = created;
          setReady(true);
        });
        created.on("click", (event: MapMouseEvent) => {
          const cluster = created.queryRenderedFeatures(event.point, {
            layers: [STAGE_CLUSTER],
          })[0];
          const clusterId: unknown = cluster?.properties.cluster_id;
          if (cluster?.geometry.type === "Point" && typeof clusterId === "number") {
            const [lon = 0, lat = 0] = cluster.geometry.coordinates;
            void created
              .getSource<GeoJSONSource>(STAGES)
              ?.getClusterExpansionZoom(clusterId)
              .then((zoom) => created.easeTo({ center: [lon, lat], zoom }));

            return;
          }
          const marker = created.queryRenderedFeatures(event.point, { layers: [MARKER_LAYER] })[0];
          const position = latest.current.positions.find(
            (item) => item.vehicle_id === marker?.properties.vehicle_id,
          );
          if (position && position.lat !== null && position.lon !== null) {
            new maplibre.Popup({ maxWidth: "240px" })
              .setLngLat([position.lon, position.lat])
              .setDOMContent(popupContent(popupLines(position)))
              .addTo(created);

            return;
          }
          const zoneId = created
            .queryRenderedFeatures(event.point, { layers: [ZONE_FILL] })
            .map((feature) => feature.properties as { id?: string; kind?: string })
            .sort((a, b) => Number(b.kind === "draft") - Number(a.kind === "draft"))
            .find((zone) => zone.id)?.id;
          const { onPick: pick, onSelectZone: select } = latest.current;
          if (zoneId && select) {
            select(zoneId);
          } else {
            pick?.({ lat: event.lngLat.lat, lon: event.lngLat.lng });
          }
        });
        for (const layer of [MARKER_LAYER, ZONE_FILL, STAGE_CLUSTER]) {
          created.on("mouseenter", layer, () => {
            created.getCanvas().style.cursor = "pointer";
          });
          created.on("mouseleave", layer, () => {
            created.getCanvas().style.cursor = latest.current.onPick ? "crosshair" : "";
          });
        }
      },
      () => {
        if (!cancelled) {
          fail();
        }
      },
    );

    return () => {
      cancelled = true;
      map.current = null;
      framed.current = false;
      instance?.remove();
    };
  }, []);
  const markers = useMemo(() => markerFeatures(positions), [positions]);
  const circles = useMemo(
    () => zoneFeatures(zones, draftZones, selectedZoneId),
    [zones, draftZones, selectedZoneId],
  );
  const marks = useMemo(() => checkpointFeatures(checkpoints), [checkpoints]);
  const stages = useMemo(() => stageFeatures(zones), [zones]);
  useEffect(() => {
    const instance = map.current;
    if (!ready || !instance) {
      return;
    }
    void instance.getSource<GeoJSONSource>(MARKERS)?.setData(markers);
    void instance.getSource<GeoJSONSource>(ZONES)?.setData(circles);
    void instance.getSource<GeoJSONSource>(CHECKPOINTS)?.setData(marks);
    void instance.getSource<GeoJSONSource>(STAGES)?.setData(stages);
    instance.getCanvas().style.cursor = onPick ? "crosshair" : "";
    const bounds = framed.current ? null : mapBounds(markers, circles, marks);
    if (bounds) {
      instance.fitBounds(bounds, { padding: 48, maxZoom: 15, duration: 0 });
      framed.current = true;
    }
  }, [ready, markers, circles, marks, stages, onPick]);

  if (failed) {
    return <>{fallback}</>;
  }

  return (
    <>
      <div className="live-map" ref={container} role="region" aria-label={label} />
      <MapLegend checkpoints={marks.features.length > 0} vehicles={markers.features.length > 0} />
    </>
  );
}

function MapLegend({ checkpoints, vehicles }: { checkpoints: boolean; vehicles: boolean }) {
  if (!checkpoints && !vehicles) {
    return null;
  }

  return (
    <ul className="live-map-legend" aria-label="Map key">
      {checkpoints &&
        (
          Object.entries(CHECKPOINT_STYLE) as [
            CheckpointState,
            (typeof CHECKPOINT_STYLE)[CheckpointState],
          ][]
        ).map(([state, style]) => (
          <li key={state}>
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <circle cx="7" cy="7" r="5" fill={style.fill} stroke={style.stroke} strokeWidth="2" />
            </svg>
            {style.label}
          </li>
        ))}
      {vehicles &&
        (Object.entries(MARKER_STYLE) as [MarkerState, (typeof MARKER_STYLE)[MarkerState]][]).map(
          ([state, style]) => (
            <li key={state}>
              <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
                <circle
                  cx="7"
                  cy="7"
                  r="5"
                  fill={style.fill}
                  stroke={style.stroke}
                  strokeWidth="2"
                />
              </svg>
              {style.label}
            </li>
          ),
        )}
    </ul>
  );
}
