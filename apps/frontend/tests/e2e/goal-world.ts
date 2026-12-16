import { createHash } from "node:crypto";

import type { Page, Route } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { paged } from "./paged";

type Kind = "owner" | "office";
type Record_ = Record<string, unknown>;
interface Reply {
  status?: number;
  json?: unknown;
}
interface Zone {
  id: string;
  name: string;
  aliases: string[];
  lat: number;
  lon: number;
  radius_m: number;
  main: boolean;
}
interface Device extends Record_ {
  imei: string;
  status: string;
  tenant_id: string | null;
  plate: string | null;
  commissioned_at: string | null;
}
interface Vehicle extends Record_ {
  id: string;
  plate: string;
  current_imei: string | null;
}
interface Fleet {
  id: string;
  kind: string;
  name: string;
  status: string;
  owner_user_id: string;
  owner_name: string | null;
  created_at: string;
}
type Owner = (typeof fixtures.data.ownerUsers)[number];

export const NOW = "2026-10-30T06:00:00Z";
export const DAY = "2026-10-30";
const STEPPED_UNTIL = "2026-10-30T06:05:00Z";
const STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: "land", type: "background", paint: { "background-color": "#edf2ed" } }],
};

const refused = (status: number, code: string): Reply => ({
  status,
  json: { error: { code, status, request_id: `goal-${code}` } },
});

function template<T>(items: readonly T[]): T {
  const item = items[0];
  if (!item) {
    throw new Error("Missing goal fixture");
  }

  return item;
}

/**
 * One fake of the API behind both apps, so what the office creates is what the owner signs in to. It answers at the
 * browser's `/api/**`, as every journey does; the real API's data path is proven by `tests/api/test_data_path.py`.
 */
export class GoalWorld {
  readonly unknown: string[] = [];
  readonly errors: string[] = [];
  readonly writes: string[] = [];
  owner: Owner | null = null;
  fleet: Fleet | null = null;
  /** The office user signs in by password alone, as the API answers for a password-only staff user. */
  passwordOnly = false;
  /** The signed-in office user's access token has run out, so the API refuses until the session is refreshed. */
  accessExpired = false;
  private seq = 900;
  readonly signedIn = { owner: false, office: false };
  private steppedUp = false;
  private readonly devices = new Map<string, Device>();
  private readonly vehicles: Vehicle[] = [];
  private draft: { id: string; created_at: string; zones: Zone[] } | null = null;
  private published: { id: string; version: number; published_at: string; zones: Zone[] } | null =
    null;
  private positions: Record_[] = [];
  private liveTrips: Record_[] = [];
  private trips: Record_[] = [];
  private alerts: Record_[] = [];

  async attach(page: Page, kind: Kind, path: string) {
    await page.clock.setFixedTime(new Date(NOW));
    page.on("pageerror", (error) => this.errors.push(`${kind}: ${error.message}`));
    await page.route("**/api/**", (route) => this.serve(route, kind));
    await page.route("**/api/map-style", (route) => route.fulfill({ json: STYLE }));
    await page.goto(`http://127.0.0.1:${kind === "owner" ? 3000 : 3001}${path}`);
  }

  /** The linked tracker reports: a run out between the two termini, the run back, and a new trip leaving the first. */
  feed() {
    const [from, to] = this.published?.zones.filter((zone) => zone.main) ?? [];
    const vehicle = this.vehicles.find((row) => row.current_imei !== null);
    if (!from || !to || !vehicle || !this.fleet) {
      throw new Error("The feed needs two published termini and a linked tracker");
    }
    const ids = { vehicle_id: vehicle.id, plate: vehicle.plate };
    const trip = (start: Zone, end: Zone, started_at: string, ended_at: string) => ({
      ...template(fixtures.data.trips),
      ...ids,
      id: this.next(),
      start_zone: start.name,
      end_zone: end.name,
      via: [],
      status: "done",
      close_reason: "arrived",
      started_at,
      ended_at,
      duration_s: (Date.parse(ended_at) - Date.parse(started_at)) / 1000,
      taken_cents: 0,
    });
    const back = trip(to, from, "2026-10-30T05:20:00Z", "2026-10-30T05:55:00Z");
    this.trips = [back, trip(from, to, "2026-10-30T04:30:00Z", "2026-10-30T05:10:00Z")];
    this.positions = [
      {
        ...template(fixtures.data.positions),
        ...ids,
        imei: vehicle.current_imei,
        lat: from.lat,
        lon: from.lon,
        zone_name: from.name,
        moving: true,
        online: true,
        stale: false,
        quarantined: false,
        speed: 12,
        time: "2026-10-30T05:59:30Z",
        received_at: "2026-10-30T05:59:31Z",
      },
    ];
    this.liveTrips = [
      {
        ...template(fixtures.data.liveTrips),
        ...ids,
        id: this.next(),
        start_zone: from.name,
        via: [],
        started_at: "2026-10-30T05:58:00Z",
        duration_s: 120,
        distance_m: 300,
      },
    ];
    this.alerts = [
      {
        ...template(fixtures.data.alerts),
        ...ids,
        id: this.next(),
        tenant_id: this.fleet.id,
        trip_id: back.id,
        status: "open",
        raised_at: back.ended_at,
        last_seen_at: back.ended_at,
      },
    ];
  }

  private next() {
    this.seq += 1;

    return `00000000-0000-4000-8000-${String(this.seq).padStart(12, "0")}`;
  }

  private actor(kind: Kind) {
    if (kind === "office" || !this.owner || !this.fleet) {
      return fixtures.actors.office;
    }

    return {
      ...fixtures.actors.owner,
      user_id: this.owner.id,
      tenant_id: this.fleet.id,
      memberships: [{ tenant_id: this.fleet.id, role: "owner", vehicle_scope: null }],
      stepped_up_until: this.steppedUp ? STEPPED_UNTIL : null,
    };
  }

  private draftOut() {
    if (!this.draft) {
      return { zone_set: null, items: [] };
    }
    const tag = createHash("md5")
      .update(JSON.stringify([this.draft.id, this.draft.zones]))
      .digest("hex");

    return {
      zone_set: {
        id: this.draft.id,
        created_at: this.draft.created_at,
        tag,
        zones: this.draft.zones.length,
      },
      items: this.draft.zones,
    };
  }

  private async serve(route: Route, kind: Kind) {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace(/^\/api(\/rada)?/, "");
    const body = (request.method() === "GET" ? null : request.postDataJSON()) as Record_ | null;
    if (request.method() !== "GET") {
      this.writes.push(`${kind} ${request.method()} ${path}`);
    }
    const reply = this.answer(`${request.method()} ${path}`, body ?? {}, url.searchParams, kind);
    if (!reply) {
      this.unknown.push(`${kind} ${request.method()} ${path}`);
      await route.fulfill(refused(404, "not_found"));

      return;
    }
    await route.fulfill(
      reply.json === undefined
        ? { status: reply.status ?? 204 }
        : { status: reply.status ?? 200, json: reply.json },
    );
  }

  private answer(call: string, body: Record_, query: URLSearchParams, kind: Kind): Reply | null {
    const [method, path = ""] = call.split(" ");
    const part = path.split("/");
    if (call === "GET /auth/status") {
      return {
        json: {
          authenticated: this.signedIn[kind],
          expires_at: this.accessExpired ? Date.parse(NOW) : Date.now() + 600_000,
          locked: false,
        },
      };
    }
    if (call === "POST /auth/refresh") {
      if (!this.signedIn[kind]) {
        return refused(401, "unauthenticated");
      }
      this.accessExpired = false;

      return { json: { authenticated: true } };
    }
    if (this.accessExpired && method === "GET") {
      return refused(401, "unauthenticated");
    }
    if (call === "GET /auth/me") {
      return this.signedIn[kind] ? { json: this.actor(kind) } : refused(401, "unauthenticated");
    }
    if (call === "POST /auth/staff/login") {
      if (this.passwordOnly) {
        this.signedIn.office = true;

        return { json: { totp_required: false, authenticated: true } };
      }

      return { json: { totp_required: true } };
    }
    if (call === "POST /auth/staff/totp") {
      this.signedIn.office = true;

      return { json: { authenticated: true } };
    }
    if (call === "POST /auth/otp/send" || call === "POST /auth/step-up/send") {
      return { json: { status: "sent_if_registered" } };
    }
    if (call === "POST /auth/otp/verify") {
      if (!this.owner || body.email !== this.owner.email) {
        return refused(401, "code_invalid");
      }
      this.signedIn.owner = true;

      return { json: { authenticated: true } };
    }
    if (call === "POST /auth/step-up") {
      this.steppedUp = true;

      return { json: { until: STEPPED_UNTIL } };
    }

    return path.startsWith("/staff/")
      ? this.office(method ?? "", part, body, query)
      : this.fleetOwner(method ?? "", path, part, body, query);
  }

  private office(method: string, part: string[], body: Record_, query: URLSearchParams) {
    const [, , resource, id, action] = part;
    if (resource === "users") {
      if (method === "POST") {
        this.owner = {
          ...template(fixtures.data.ownerUsers),
          id: this.next(),
          name: String(body.name),
          phone: "+254712000111",
          email: typeof body.email === "string" ? body.email : null,
          created_at: NOW,
        };

        return { status: 201, json: this.owner };
      }
      if (id) {
        return id === this.owner?.id ? { json: this.owner } : refused(404, "not_found");
      }
      const kind = query.get("kind");

      return {
        json: paged<unknown>(
          kind === "owner_user"
            ? this.owner
              ? [this.owner]
              : []
            : kind
              ? []
              : fixtures.data.staff,
          query,
        ),
      };
    }
    if (resource === "fleets") {
      if (method === "POST") {
        this.fleet = {
          id: this.next(),
          kind: String(body.kind),
          name: String(body.name),
          status: "active",
          owner_user_id: String(body.owner_user_id),
          owner_name: this.owner?.name ?? null,
          created_at: NOW,
        };

        return { status: 201, json: this.fleet };
      }
      const fleets = [...(this.fleet ? [this.fleet] : []), ...fixtures.data.customers];
      if (id) {
        const fleet = fleets.find((row) => row.id === id);

        return fleet ? { json: fleet } : refused(404, "not_found");
      }
      const q = query.get("q")?.toLowerCase();

      return {
        json: paged(
          fleets.filter(
            (row) =>
              (!query.get("status") || row.status === query.get("status")) &&
              (!q || row.name.toLowerCase().includes(q)),
          ),
          query,
        ),
      };
    }
    if (resource === "technician-phones") {
      return method === "GET" && id === "pending" && action === "count"
        ? { json: { total: 0 } }
        : null;
    }
    if (resource === "deletion-requests") {
      return method === "GET" && !id ? { json: { items: [], next: null } } : null;
    }
    if (resource !== "devices") {
      return null;
    }
    if (id === "rejected") {
      return { json: { items: [] } };
    }
    if (method === "POST" && !id) {
      const device: Device = {
        ...template(fixtures.data.devices),
        imei: String(body.imei),
        model: String(body.model),
        sim_iccid: typeof body.sim_iccid === "string" ? body.sim_iccid : null,
        status: "stock",
        tenant_id: null,
        plate: null,
        online: false,
        quarantined: false,
        commissioned_at: null,
        first_seen: null,
        last_seen: null,
        created_at: NOW,
      };
      this.devices.set(device.imei, device);

      return { status: 201, json: device };
    }
    if (!id) {
      const status = query.get("status");

      return {
        json: paged(
          [...this.devices.values()].filter((row) => !status || row.status === status),
          query,
        ),
      };
    }
    const device = this.devices.get(id);
    if (!device) {
      return refused(404, method === "GET" && !action ? "not_found" : "device_unknown");
    }
    if (action === "commands") {
      return { json: { items: [] } };
    }
    if (action === "assign") {
      if (device.status !== "stock" || device.tenant_id !== null) {
        return refused(409, "device_not_in_stock");
      }
      if (body.tenant_id !== this.fleet?.id) {
        return refused(404, "tenant_not_found");
      }
      Object.assign(device, { status: "assigned", tenant_id: this.fleet.id });

      return { json: device };
    }
    if (action === "commissioned") {
      device.commissioned_at = NOW;

      return {};
    }

    return action ? null : { json: device };
  }

  private fleetOwner(
    method: string,
    path: string,
    part: string[],
    body: Record_,
    query: URLSearchParams,
  ): Reply | null {
    const [, root, resource, id, action] = part;
    if (path === "/me/ownership-transfers" && method === "GET") {
      return { json: { items: [] } };
    }
    if (path === "/fleet/vehicles" && method === "POST") {
      const vehicle: Vehicle = {
        id: this.next(),
        plate: String(body.plate).trim().toUpperCase(),
        model: typeof body.model === "string" ? body.model : null,
        seats: null,
        status: "active",
        current_imei: null,
        device_since: null,
        payment_target_kind: null,
        payment_target_ref: null,
        created_at: NOW,
      };
      this.vehicles.push(vehicle);

      return { status: 201, json: vehicle };
    }
    if (path === "/fleet/vehicles") {
      return { json: { items: this.vehicles, total: this.vehicles.length } };
    }
    if (root === "fleet" && resource === "vehicles" && id) {
      const vehicle = this.vehicles.find((row) => row.id === id);
      if (!vehicle) {
        return refused(404, "vehicle_not_found");
      }
      if (action === "tracker" && method === "PUT") {
        if (!this.steppedUp) {
          return refused(403, "step_up_required");
        }
        const device = this.devices.get(String(body.imei));
        if (!device || device.tenant_id !== this.fleet?.id) {
          return refused(404, "device_not_found");
        }
        Object.assign(vehicle, { current_imei: device.imei, device_since: NOW });
        device.plate = vehicle.plate;
      }

      return action && action !== "tracker" ? null : { json: vehicle };
    }
    if (path === "/fleet/zones") {
      const set = this.published;

      return {
        json: set
          ? {
              zone_set: {
                id: set.id,
                version: set.version,
                published_at: set.published_at,
                zones: set.zones.length,
              },
              items: set.zones,
            }
          : { zone_set: null, items: [] },
      };
    }
    if (path.startsWith("/fleet/zones/draft")) {
      return this.zoneDraft(method, path, body);
    }
    if (path === "/live/map") {
      return { json: fixtures.liveMap };
    }
    if (path === "/live/positions") {
      return { json: { items: this.positions } };
    }
    if (path === "/live/trips") {
      return { json: { items: this.liveTrips } };
    }
    if (path === "/fleet/noise-runs/visibility") {
      return {
        json: {
          items: ["loop", "garage", "car_wash", "fuel", "positioning"].map((kind) => ({
            kind,
            shown: false,
            owner: null,
          })),
        },
      };
    }
    if (path === "/reports/first-days") {
      return { json: { trips_from: DAY, payments_from: DAY, reports_from: DAY } };
    }
    if (path === "/reports/fleet-days") {
      return { json: { items: [] } };
    }
    if (path === "/trips") {
      return { json: { items: query.get("day") === DAY ? this.trips : [], before: null } };
    }
    if (root === "trips" && resource) {
      const trip = this.trips.find((row) => row.id === resource);

      return trip ? { json: trip } : refused(404, "trip_not_found");
    }
    if (path === "/alerts") {
      const status = query.get("status");

      return {
        json: {
          items: this.alerts.filter((row) => !status || row.status === status),
          next_cursor: null,
        },
      };
    }
    if (root === "alerts" && resource && method === "POST" && id === "acknowledge") {
      const alert = this.alerts.find((row) => row.id === resource);
      if (!alert) {
        return refused(404, "not_found");
      }
      Object.assign(alert, { status: "acknowledged", acknowledged_at: NOW });

      return { json: alert };
    }

    return null;
  }

  private zoneDraft(method: string, path: string, body: Record_): Reply | null {
    const zoneId = /^\/fleet\/zones\/draft\/zones\/([0-9a-f-]{36})$/.exec(path)?.[1];
    if (path === "/fleet/zones/draft") {
      if (method === "POST" && !this.draft) {
        this.draft = {
          id: this.next(),
          created_at: NOW,
          zones: [...(this.published?.zones ?? [])],
        };
      }

      return { json: this.draftOut() };
    }
    if (!this.draft) {
      return refused(409, "no_draft");
    }
    const zone = (id: string): Zone => ({
      id,
      name: String(body.name),
      aliases: [],
      lat: Number(body.lat),
      lon: Number(body.lon),
      radius_m: Number(body.radius_m),
      main: body.main === true,
    });
    if (path === "/fleet/zones/draft/zones" && method === "POST") {
      const added = zone(this.next());
      this.draft.zones.push(added);

      return { status: 201, json: added };
    }
    if (zoneId && method === "PUT") {
      const replaced = zone(zoneId);
      this.draft.zones = this.draft.zones.map((row) => (row.id === zoneId ? replaced : row));

      return { json: replaced };
    }
    if (zoneId && method === "DELETE") {
      this.draft.zones = this.draft.zones.filter((row) => row.id !== zoneId);

      return {};
    }
    if (path === "/fleet/zones/draft/publish" && method === "POST") {
      if (!this.steppedUp) {
        return refused(403, "step_up_required");
      }
      if (body.tag !== this.draftOut().zone_set?.tag) {
        return refused(409, "draft_changed");
      }
      if (!this.draft.zones.some((row) => row.main)) {
        return refused(400, "main_zone_required");
      }
      this.published = {
        id: this.draft.id,
        version: (this.published?.version ?? 0) + 1,
        published_at: NOW,
        zones: this.draft.zones,
      };
      this.draft = null;

      return {
        json: {
          id: this.published.id,
          version: this.published.version,
          published_at: NOW,
          zones: this.published.zones.length,
        },
      };
    }

    return null;
  }
}
