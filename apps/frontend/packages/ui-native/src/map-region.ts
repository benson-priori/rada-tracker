export interface LatLon {
  lat: number;
  lon: number;
}

export interface MapRegion {
  latitude: number;
  longitude: number;
  latitudeDelta: number;
  longitudeDelta: number;
}

const onEarth = (point: LatLon) =>
  Number.isFinite(point.lat) &&
  Number.isFinite(point.lon) &&
  Math.abs(point.lat) <= 90 &&
  Math.abs(point.lon) <= 180;

/** The smallest region that shows every point with a margin; null when there is nothing real to show. */
export function fitRegion(
  points: readonly LatLon[],
  { minSpan = 0.01, margin = 0.25 }: { minSpan?: number; margin?: number } = {},
): MapRegion | null {
  const real = points.filter(onEarth);
  if (!real.length) {
    return null;
  }
  const lats = real.map((point) => point.lat);
  const lons = real.map((point) => point.lon);
  const [south, north] = [Math.min(...lats), Math.max(...lats)];
  const [west, east] = [Math.min(...lons), Math.max(...lons)];
  const span = (low: number, high: number) => Math.max((high - low) * (1 + 2 * margin), minSpan);

  return {
    latitude: (south + north) / 2,
    longitude: (west + east) / 2,
    latitudeDelta: span(south, north),
    longitudeDelta: span(west, east),
  };
}
