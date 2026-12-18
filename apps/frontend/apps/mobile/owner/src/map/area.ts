export interface Point {
  lat: number;
  lon: number;
}

export interface Area extends Point {
  radiusM: number;
}

export const RADIUS_CHOICES_M = [50, 100, 200, 500] as const;
export const DEFAULT_RADIUS_M = 100;
export const LONGEST_STRETCH_M = 2_000;

const SMALLEST_STRETCH_RADIUS_M = 50;
const STRETCH_EDGE_M = 30;
const DEGREE_M = 111_320;

export function metresBetween(from: Point, to: Point): number {
  const north = (to.lat - from.lat) * DEGREE_M;
  const east =
    (to.lon - from.lon) * DEGREE_M * Math.cos((((from.lat + to.lat) / 2) * Math.PI) / 180);

  return Math.hypot(north, east);
}

/** One circle over the whole stretch, a little past both ends so a vehicle standing at either end is inside it. */
export function stretchArea(start: Point, end: Point): Area {
  const reach = metresBetween(start, end) / 2 + STRETCH_EDGE_M;

  return {
    lat: (start.lat + end.lat) / 2,
    lon: (start.lon + end.lon) / 2,
    radiusM: Math.max(SMALLEST_STRETCH_RADIUS_M, Math.ceil(reach / 10) * 10),
  };
}

export function stretchProblem(start: Point, end: Point): string | null {
  const apart = metresBetween(start, end);

  return apart > LONGEST_STRETCH_M
    ? `The start and end are ${(apart / 1000).toFixed(1)} km apart. Keep them within ${LONGEST_STRETCH_M / 1000} km, or name each end as its own place.`
    : null;
}

/** Said when the phone's own error is wider than the area, so the pin may be outside the place being named. */
export function roughFixLine(accuracyM: number | null, radiusM: number): string | null {
  return accuracyM !== null && accuracyM > radiusM
    ? `This phone is only sure of its position to about ${Math.round(accuracyM)} m. Check the pin, and drag it or tap the map to move it.`
    : null;
}

export function touchedLine(
  area: Area,
  zones: readonly (Area & { name: string })[],
): string | null {
  const names = zones
    .filter((zone) => metresBetween(area, zone) < area.radiusM + zone.radiusM)
    .map((zone) => zone.name);

  return names.length ? `This overlaps ${[...new Set(names)].join(", ")}.` : null;
}

export interface NamedPlace extends Area {
  id: string;
  name: string;
  aliases: readonly string[];
}

export interface PlaceNames {
  name: string;
  aliases: string[];
}

export const OTHER_NAMES_MAX = 10;

const same = (one: string, other: string) =>
  one.trim().toLowerCase() === other.trim().toLowerCase();

/** The place a point is in: of the circles that hold it, the one with the nearest centre. */
export function placeAt(point: Point, places: readonly NamedPlace[]): NamedPlace | null {
  return (
    places
      .map((place) => ({ place, away: metresBetween(point, place) }))
      .filter(({ place, away }) => away <= place.radiusM)
      .sort((one, other) => one.away - other.away)[0]?.place ?? null
  );
}

/** The place that already goes by a name, as its main name or another one. */
export function placeCalled(
  name: string,
  places: readonly NamedPlace[],
  besides: string | null = null,
): NamedPlace | null {
  return (
    places.find(
      (place) =>
        place.id !== besides && [place.name, ...place.aliases].some((known) => same(known, name)),
    ) ?? null
  );
}

/** The old name stays as another name, unless a different place goes by it too or there is no room for it. */
export function renamedTo(
  place: NamedPlace,
  name: string,
  places: readonly NamedPlace[],
): PlaceNames {
  const others = place.aliases.filter((alias) => !same(alias, name));
  const keeps =
    !same(place.name, name) &&
    others.length < OTHER_NAMES_MAX &&
    !placeCalled(place.name, places, place.id);

  return { name: name.trim(), aliases: keeps ? [...others, place.name] : others };
}

/** The place's names with one more, or null when it goes by that name already or has no room for another. */
export function alsoCalled(place: NamedPlace, name: string): PlaceNames | null {
  return placeCalled(name, [place]) || place.aliases.length >= OTHER_NAMES_MAX
    ? null
    : { name: place.name, aliases: [...place.aliases, name.trim()] };
}

export function savedLine({ name, main }: { name: string; main: boolean }): string {
  return main
    ? `${name} is saved. From now on, trips can start and end there.`
    : `${name} is saved. Vehicles rest there, so it will not start or end a trip.`;
}

/** The least of the map worth showing around an area: its whole edge, and the streets beside it. */
export const mapSpan = (area: Area | null): number =>
  Math.max(0.006, ((area?.radiusM ?? 0) * 3) / DEGREE_M);
