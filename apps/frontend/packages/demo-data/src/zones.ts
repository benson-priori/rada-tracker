import { ApiError } from "@rada/api-client";

type Row = Record<string, unknown>;

interface Draft {
  id: string;
  created_at: string;
  zones: Row[];
  revision: number;
}

const KEYS = new Set([
  "zones",
  "areaName",
  "zoneNames",
  "zoneDraft",
  "zoneDraftOpen",
  "zoneAdd",
  "zoneReplace",
  "zoneRemove",
  "zonePublish",
]);

const ordered = (zones: readonly Row[]) =>
  [...zones].sort(
    (a, b) => Number(b.main) - Number(a.main) || String(a.name).localeCompare(String(b.name)),
  );

const goesBy = (zone: Row, name: string) =>
  [zone.name, ...(zone.aliases as string[])].some(
    (known) => String(known).toLowerCase() === name.toLowerCase(),
  );

/** The fleet's published zones and its one draft, in memory, answering as the API does. */
export function createDemoZones(seed: readonly Row[]) {
  let published: Row[] = seed.map(({ zone_set_id: _set, ...zone }) => zone);
  const seededSet = seed[0]?.zone_set_id;
  let setId = typeof seededSet === "string" ? seededSet : crypto.randomUUID();
  let version = published.length ? 1 : 0;
  let publishedAt = "2026-10-01T08:00:00Z";
  let draft: Draft | null = null;

  const tag = (current: Draft) => current.revision.toString(16).padStart(32, "0");
  const draftView = () =>
    draft
      ? {
          zone_set: {
            id: draft.id,
            zones: draft.zones.length,
            created_at: draft.created_at,
            tag: tag(draft),
          },
          items: ordered(draft.zones),
        }
      : { zone_set: null, items: [] };
  const open = () => {
    draft ??= {
      id: crypto.randomUUID(),
      created_at: new Date().toISOString(),
      zones: published.map((zone) => ({ ...zone, id: crypto.randomUUID() })),
      revision: 1,
    };

    return draft;
  };
  const zoneOf = (id: string, body: Row, known: readonly string[] = []) => {
    const { lat, lon, radius_m, main } = body;
    const name = String(body.name).trim();
    const aliases = known.filter((alias) => alias.toLowerCase() !== name.toLowerCase());

    return { id, name, aliases, lat, lon, radius_m, main };
  };
  const indexIn = (current: Draft | null, zoneId: string) => {
    const index = current?.zones.findIndex((zone) => zone.id === zoneId) ?? -1;
    if (!current || index < 0) {
      throw new ApiError(404, "not_found");
    }

    return { current, index };
  };
  const publish = (body: Row) => {
    if (!draft?.zones.length) {
      throw new ApiError(409, "zone_set_empty");
    }
    if (body.tag !== tag(draft)) {
      throw new ApiError(409, "draft_changed");
    }
    if (!draft.zones.some((zone) => zone.main)) {
      throw new ApiError(409, "main_zone_required");
    }
    published = draft.zones;
    setId = draft.id;
    version += 1;
    publishedAt = new Date().toISOString();
    draft = null;

    return { id: setId, version, published_at: publishedAt, zones: published.length };
  };

  const nameArea = (body: Row) => {
    const area = zoneOf(crypto.randomUUID(), { ...body, main: body.overnight !== true });
    if ([...published, ...(draft?.zones ?? [])].some((zone) => goesBy(zone, area.name))) {
      throw new ApiError(409, "zone_name_taken");
    }
    published = [...published, area];
    version += 1;
    publishedAt = new Date().toISOString();
    if (draft) {
      draft.zones.push({ ...area, id: crypto.randomUUID() });
      draft.revision += 1;
    }

    return area;
  };
  const setNames = (zoneId: string, body: Row) => {
    const zone = published.find((item) => item.id === zoneId);
    if (!zone) {
      throw new ApiError(404, "not_found");
    }
    const name = String(body.name).trim();
    const aliases = body.aliases as string[];
    if (
      published.some((item) => item !== zone && [name, ...aliases].some((n) => goesBy(item, n)))
    ) {
      throw new ApiError(409, "zone_name_taken");
    }
    const renamed = { ...zone, name, aliases };
    published = published.map((item) => (item === zone ? renamed : item));
    version += 1;
    publishedAt = new Date().toISOString();
    if (draft) {
      draft.zones = draft.zones.map((item) =>
        item.name === zone.name ? { ...item, name, aliases } : item,
      );
      draft.revision += 1;
    }

    return renamed;
  };

  return {
    handles: (key: string) => KEYS.has(key),
    respond(key: string, path: string, body: Row): unknown {
      const zoneId = path.split("/").at(-1) ?? "";
      if (key === "zones") {
        return {
          zone_set: version
            ? { id: setId, version, published_at: publishedAt, zones: published.length }
            : null,
          items: ordered(published),
        };
      }
      if (key === "areaName") {
        return nameArea(body);
      }
      if (key === "zoneNames") {
        return setNames(path.split("/").at(-2) ?? "", body);
      }
      if (key === "zoneDraftOpen") {
        open();
      }
      if (key === "zoneDraft" || key === "zoneDraftOpen") {
        return draftView();
      }
      if (key === "zoneAdd") {
        const current = open();
        const zone = zoneOf(crypto.randomUUID(), body);
        current.zones.push(zone);
        current.revision += 1;

        return zone;
      }
      if (key === "zonePublish") {
        return publish(body);
      }
      const { current, index } = indexIn(draft, zoneId);
      current.revision += 1;
      if (key === "zoneRemove") {
        current.zones.splice(index, 1);

        return undefined;
      }
      const zone = zoneOf(zoneId, body, current.zones[index]?.aliases as string[]);
      current.zones[index] = zone;

      return zone;
    },
  };
}
