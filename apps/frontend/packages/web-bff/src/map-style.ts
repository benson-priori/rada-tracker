import { DEFAULT_MAP_STYLE_URL, mapStyleOrigin } from "./csp";

const HIDDEN_SOURCE_LAYERS: ReadonlySet<string> = new Set(["poi", "transit"]);
const FRESH_MS = 6 * 3600_000;
const RETRY_MS = 60_000;
const FETCH_TIMEOUT_MS = 8000;
const MAX_STYLE_BYTES = 512 * 1024;

interface StyleLayer {
  id: string;
  "source-layer"?: string;
}

interface StyleDocument {
  version: number;
  layers: StyleLayer[];
}

function isStyle(value: unknown): value is StyleDocument {
  return (
    typeof value === "object" &&
    value !== null &&
    "version" in value &&
    "layers" in value &&
    Array.isArray(value.layers)
  );
}

/** The upstream style without the layers that draw OpenStreetMap's shops, bus stops and other points of interest. */
export function ownMapStyle(upstream: unknown): StyleDocument {
  if (!isStyle(upstream)) {
    throw new Error("The map style has no layers");
  }

  return {
    ...upstream,
    layers: upstream.layers.filter(
      (layer) => !HIDDEN_SOURCE_LAYERS.has(layer["source-layer"] ?? ""),
    ),
  };
}

let cached: { url: string; at: number; body: string } | null = null;

async function upstreamStyle(url: string): Promise<string> {
  const response = await fetch(url, {
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    headers: { Accept: "application/json" },
  });
  const text = await response.text();
  if (!response.ok || text.length > MAX_STYLE_BYTES) {
    throw new Error(`Map style upstream answered ${response.status}`);
  }

  return JSON.stringify(ownMapStyle(JSON.parse(text)));
}

/**
 * Serves the configured style (`RADA_MAP_STYLE_URL`, OpenFreeMap Liberty by default) with the POI layers removed.
 * Tiles, sprites and glyphs still load from the style's own host, which `mapStyleOrigin` already allows.
 * A stale copy is served when the upstream is down, so a short outage does not blank the map.
 */
export async function handleMapStyle(
  env: Readonly<Record<string, string | undefined>>,
  now: number = Date.now(),
): Promise<Response> {
  mapStyleOrigin(env);
  const url = env.RADA_MAP_STYLE_URL?.trim() || DEFAULT_MAP_STYLE_URL;
  let current = cached?.url === url ? cached : null;
  if (!current || now - current.at > FRESH_MS) {
    try {
      current = { url, at: now, body: await upstreamStyle(url) };
    } catch (error) {
      console.error(JSON.stringify({ event: "bff.map_style_failed", message: String(error) }));
      if (!current) {
        return new Response(null, { status: 502, headers: { "Cache-Control": "no-store" } });
      }
      current = { ...current, at: now - FRESH_MS + RETRY_MS };
    }
    cached = current;
  }

  return new Response(current.body, {
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
      "X-Content-Type-Options": "nosniff",
    },
  });
}
