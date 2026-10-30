import { expect, type Page } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";

export class Workspace {
  readonly page: Page;
  readonly kind: "owner" | "office";
  readonly errors: string[] = [];
  private readonly acknowledged = new Set<string>();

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
        };
      } else if (resource === "/reports/fleet-days") {
        body = { items: fixtures.data.reports.slice(-Number(url.searchParams.get("days") ?? 7)) };
      } else if (resource === "/reports/vehicle-days") {
        body = { items: fixtures.data.vehicleDays, after_plate: null };
      } else if (resource === "/me/profile") {
        body = {
          user_id: fixtures.actors[this.kind].user_id,
          kind: this.kind === "office" ? "staff" : "owner_user",
          name: "James Kamau",
          phone: "+254712345678",
          email: this.kind === "office" ? "office@example.invalid" : null,
          has_password: this.kind === "office",
          has_totp: this.kind === "office",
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
      } else if (resource === "/team/members") {
        body = { items: fixtures.data.members };
      } else if (resource === "/team/invites") {
        body = { items: fixtures.data.invites };
      } else if (resource === "/staff/fleets") {
        body = {
          items: fixtures.data.customers.filter(
            (row) =>
              !url.searchParams.get("status") || row.status === url.searchParams.get("status"),
          ),
        };
      } else if (resource === "/staff/users") {
        body = {
          items:
            url.searchParams.get("kind") === "technician"
              ? fixtures.data.technicianUsers
              : fixtures.data.staff,
        };
      } else if (resource === "/staff/devices") {
        body = {
          items: fixtures.data.devices.filter(
            (row) =>
              !url.searchParams.get("status") || row.status === url.searchParams.get("status"),
          ),
        };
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
      await route.fulfill({ json: body });
    });
    await this.page.goto(`http://127.0.0.1:${this.kind === "owner" ? 3000 : 3001}${path}`);
    await expect(this.page.getByRole("button", { name: "Sign out", exact: true })).toBeVisible();
  }

  async openDetails(name: string) {
    await this.page.getByRole("button", { name, exact: true }).click();
    await expect(this.page.getByRole("dialog")).toBeVisible();
  }
}
