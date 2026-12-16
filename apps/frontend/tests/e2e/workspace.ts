import { expect, type Page } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { paged } from "./paged";

export class Workspace {
  readonly page: Page;
  readonly kind: "owner" | "office";
  readonly errors: string[] = [];
  private readonly acknowledged = new Set<string>();
  private readonly assigned = new Set<string>();
  private cash: typeof fixtures.cashHandin | null = null;
  private readonly owners: (typeof fixtures.data.ownerUsers)[number][] = [];
  private readonly fleets: (typeof fixtures.data.customers)[number][] = [];
  mapStyleStatus = 200;
  audit: {
    id: number;
    at: string;
    actor: string | null;
    tenant: string | null;
    what: string;
    meta: Record<string, unknown>;
  }[] = fixtures.data.audit;

  constructor(page: Page, kind: "owner" | "office" = "owner") {
    this.page = page;
    this.kind = kind;
    page.on("pageerror", (error) => this.errors.push(error.message));
  }

  async open(path: string) {
    await this.page.route("**/api/**", async (route) => {
      const url = new URL(route.request().url());
      const resource = url.pathname.replace(/^\/api\/rada/, "");
      let body: unknown;
      if (url.pathname === "/api/auth/me") {
        body = fixtures.actors[this.kind];
      } else if (resource === "/fleet/vehicles") {
        body = {
          items: fixtures.data.vehicles.map(({ tenant_id, ...vehicle }) => {
            void tenant_id;

            return vehicle;
          }),
          total: fixtures.data.vehicles.length,
        };
      } else if (resource === "/reports/first-days") {
        body = {
          trips_from: "2026-10-01",
          payments_from: "2026-10-01",
          reports_from: "2026-10-01",
        };
      } else if (resource === "/reports/fleet-days") {
        body = { items: fixtures.data.reports.slice(-Number(url.searchParams.get("days") ?? 7)) };
      } else if (resource === "/reports/vehicle-days") {
        body = { items: fixtures.data.vehicleDays, after_plate: null };
      } else if (resource === "/me/profile") {
        body = {
          user_id: fixtures.actors[this.kind].user_id,
          kind: this.kind === "office" ? "staff" : "owner_user",
          kinds: fixtures.actors[this.kind].kinds,
          name: "James Kamau",
          phone: "+254712345678",
          email: this.kind === "office" ? "office@example.invalid" : "james.kamau@example.invalid",
          has_password: this.kind === "office",
          has_totp: false,
          cooling_until: null,
          created_at: "2026-10-01T08:00:00Z",
        };
      } else if (resource === "/sessions") {
        body = { items: fixtures.data.sessions };
      } else if (resource === "/alerts") {
        const rows = fixtures.data.alerts
          .map((row) =>
            this.acknowledged.has(row.id)
              ? { ...row, status: "acknowledged", acknowledged_at: "2026-10-29T08:00:00Z" }
              : row,
          )
          .filter(
            (row) =>
              !url.searchParams.get("status") || row.status === url.searchParams.get("status"),
          );
        const limit = Number(url.searchParams.get("limit") ?? 50);
        const offset = Number(url.searchParams.get("cursor") ?? 0);
        body = {
          items: rows.slice(offset, offset + limit),
          next_cursor: offset + limit < rows.length ? String(offset + limit) : null,
        };
      } else if (
        /^\/alerts\/[0-9a-f-]+\/acknowledge$/.test(resource) &&
        route.request().method() === "POST"
      ) {
        const alert = fixtures.data.alerts.find((row) => row.id === resource.split("/")[2]);
        if (!alert) {
          await route.fulfill({
            status: 404,
            json: { error: { code: "not_found", status: 404, request_id: "e2e-alert-not-found" } },
          });

          return;
        }
        this.acknowledged.add(alert.id);
        body = { ...alert, status: "acknowledged", acknowledged_at: "2026-10-29T08:00:00Z" };
      } else if (resource === "/live/positions") {
        body = { items: fixtures.data.positions };
      } else if (resource === "/live/trips") {
        body = { items: fixtures.data.liveTrips };
      } else if (resource === "/live/map") {
        body = fixtures.liveMap;
      } else if (resource === "/fleet/zones") {
        body = {
          zone_set: {
            id: fixtures.data.zones[0]?.zone_set_id,
            version: 3,
            published_at: "2026-10-28T09:00:00Z",
            zones: fixtures.data.zones.length,
          },
          items: fixtures.data.zones.map(({ zone_set_id, ...zone }) => {
            void zone_set_id;

            return zone;
          }),
        };
      } else if (resource === "/fleet/zones/draft" && route.request().method() === "GET") {
        body = { zone_set: null, items: [] };
      } else if (resource === "/trips") {
        body = {
          items: fixtures.data.trips.slice(0, Number(url.searchParams.get("limit") ?? 50)),
          before: null,
        };
      } else if (resource === "/payments/hesabu") {
        body = { day: "2026-10-27", ...paged(fixtures.data.hesabu, url.searchParams) };
      } else if (/^\/trips\/[0-9a-f-]+$/.test(resource)) {
        body = fixtures.data.trips.find((row) => row.id === resource.split("/")[2]);
        if (!body) {
          await route.fulfill({
            status: 404,
            json: { error: { code: "trip_not_found", status: 404, request_id: "e2e-trip" } },
          });

          return;
        }
      } else if (resource === "/payments/unmatched") {
        body = paged(
          fixtures.data.unmatched.filter((row) => !this.assigned.has(row.id)),
          url.searchParams,
        );
      } else if (
        /^\/payments\/[0-9a-f-]+\/assign$/.test(resource) &&
        route.request().method() === "POST"
      ) {
        const payment = fixtures.data.unmatched.find((row) => row.id === resource.split("/")[2]);
        const input = route.request().postDataJSON() as { trip_id: string; reason: string };
        const trip = fixtures.data.trips.find((row) => row.id === input.trip_id);
        if (!payment || !trip) {
          await route.fulfill({
            status: 404,
            json: { error: { code: "not_found", status: 404, request_id: "e2e-assign" } },
          });

          return;
        }
        this.assigned.add(payment.id);
        body = {
          ...payment,
          state: "assigned",
          reason: null,
          trip_id: trip.id,
          vehicle_id: trip.vehicle_id,
          plate: trip.plate,
        };
      } else if (/^\/payments\/vehicles\/[0-9a-f-]+\/cash-handin$/.test(resource)) {
        const vehicle = fixtures.data.vehicles.find((row) => row.id === resource.split("/")[3]);
        const day = url.searchParams.get("day");
        if (route.request().method() === "PUT") {
          const input = route.request().postDataJSON() as {
            amount_cents: number;
            note: string | null;
          };
          this.cash = {
            ...fixtures.cashHandin,
            vehicle_id: vehicle?.id ?? fixtures.cashHandin.vehicle_id,
            plate: vehicle?.plate ?? fixtures.cashHandin.plate,
            operating_day: day ?? fixtures.cashHandin.operating_day,
            amount_cents: input.amount_cents,
            note: input.note,
            version: (this.cash?.version ?? 0) + 1,
          };
        }
        body = this.cash;
      } else if (resource === "/team/members") {
        body = { items: fixtures.data.members };
      } else if (resource === "/team/invites") {
        body = { items: fixtures.data.invites };
      } else if (resource === "/staff/users" && route.request().method() === "POST") {
        const input = route.request().postDataJSON() as { name: string; email: string | null };
        const [template] = fixtures.data.ownerUsers;
        if (!template) {
          throw new Error("Missing owner user fixture");
        }
        const owner = {
          ...template,
          id: "00000000-0000-4000-8000-000000000611",
          name: input.name,
          phone: "+254712000111",
          email: input.email,
          created_at: "2026-10-30T08:00:00Z",
        };
        this.owners.push(owner);
        await route.fulfill({ status: 201, json: owner });

        return;
      } else if (resource === "/staff/fleets" && route.request().method() === "POST") {
        const input = route.request().postDataJSON() as {
          kind: string;
          name: string;
          owner_user_id: string;
        };
        const holder = [...this.owners, ...fixtures.data.ownerUsers].find(
          (row) => row.id === input.owner_user_id,
        );
        if (!holder) {
          throw new Error("Missing owner user fixture");
        }
        const fleet = {
          id: "00000000-0000-4000-8000-000000000011",
          kind: input.kind,
          name: input.name,
          status: "active",
          owner_user_id: input.owner_user_id,
          owner_name: holder.name,
          created_at: "2026-10-30T08:00:00Z",
        };
        this.fleets.push(fleet);
        await route.fulfill({ status: 201, json: fleet });

        return;
      } else if (/^\/staff\/fleets\/[0-9a-f-]{36}$/.test(resource)) {
        body = [...this.fleets, ...fixtures.data.customers].find(
          (row) => row.id === resource.split("/")[3],
        );
      } else if (/^\/staff\/users\/[0-9a-f-]{36}$/.test(resource)) {
        body = [...this.owners, ...fixtures.data.ownerUsers].find(
          (row) => row.id === resource.split("/")[3],
        );
      } else if (resource === "/staff/fleets") {
        body = paged(
          [...this.fleets, ...fixtures.data.customers].filter(
            (row) =>
              !url.searchParams.get("status") || row.status === url.searchParams.get("status"),
          ),
          url.searchParams,
        );
      } else if (resource === "/staff/users") {
        const kind = url.searchParams.get("kind");
        body = paged<unknown>(
          kind === "technician"
            ? fixtures.data.technicianUsers
            : kind === "owner_user"
              ? [...this.owners, ...fixtures.data.ownerUsers]
              : fixtures.data.staff,
          url.searchParams,
        );
      } else if (resource === "/staff/devices") {
        body = paged(
          fixtures.data.devices.filter(
            (row) =>
              !url.searchParams.get("status") || row.status === url.searchParams.get("status"),
          ),
          url.searchParams,
        );
      } else if (resource === "/staff/audit") {
        body = { items: this.audit, before: null };
      } else if (resource === "/staff/technician-phones/pending") {
        body = { items: [], total: 0 };
      } else if (resource === "/staff/technician-phones/pending/count") {
        body = { total: 0 };
      } else if (resource === "/staff/technician-phones/auto-approvals") {
        body = { items: [] };
      } else if (resource === "/staff/devices/rejected") {
        body = { items: fixtures.data.rejectedDevices };
      } else if (/^\/staff\/devices\/\d{15}\/commands$/.test(resource)) {
        body = { items: fixtures.data.deviceCommands };
      } else {
        await route.fulfill({
          status: 404,
          json: { error: { code: "not_found", status: 404, request_id: "e2e-unknown-route" } },
        });

        return;
      }
      await route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
    });
    await this.page.route("**/api/map-style", (route) =>
      this.mapStyleStatus === 200
        ? route.fulfill({
            json: {
              version: 8,
              sources: {},
              layers: [
                { id: "land", type: "background", paint: { "background-color": "#edf2ed" } },
              ],
            },
          })
        : route.fulfill({ status: this.mapStyleStatus, body: "" }),
    );
    await this.page.goto(`http://127.0.0.1:${this.kind === "owner" ? 3000 : 3001}${path}`);
    await expect(this.page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();
  }

  async openDetails(name: string) {
    await this.page.getByRole("button", { name, exact: true }).click();
    await expect(this.page.getByRole("dialog")).toBeVisible();
  }
}
