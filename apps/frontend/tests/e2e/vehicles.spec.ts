import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const VEHICLE_ROUTES =
  /\/api\/rada\/(?:fleet\/vehicles(?:\/[0-9a-f-]{36}(?:\/tracker)?)?|auth\/step-up(?:\/send)?)$/;
const IMEI = "356307042441013";
const VEHICLE_ID = "00000000-0000-4000-8000-000000000990";
const TRACKER = `/fleet/vehicles/${VEHICLE_ID}/tracker`;

function first<T>(items: readonly T[]): T {
  const item = items[0];
  if (!item) {
    throw new Error("Missing test fixture");
  }

  return item;
}

test("an owner adds a vehicle by its plate as typed, links its tracker after a texted code and unlinks it", async ({
  page,
}, info) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  const { tenant_id, ...template } = first(fixtures.data.vehicles);
  void tenant_id;
  let added: typeof template | null = null;
  let steppedUp = false;
  const writes: { method: string; path: string; body: unknown }[] = [];
  await page.route(VEHICLE_ROUTES, async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (method === "GET") {
      if (added && path === `/fleet/vehicles/${VEHICLE_ID}`) {
        await route.fulfill({ json: added });
      } else {
        await route.fallback();
      }

      return;
    }
    writes.push({ method, path, body: request.postDataJSON() as unknown });
    if (path === "/fleet/vehicles") {
      added = {
        ...template,
        id: VEHICLE_ID,
        plate: "KDM 295M",
        model: null,
        seats: null,
        status: "active",
        current_imei: null,
        device_since: null,
        payment_target_ref: null,
      };
      await route.fulfill({ status: 201, json: added });
    } else if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else if (path === "/auth/step-up") {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-10-30T09:15:00Z" } });
    } else if (!steppedUp) {
      await route.fulfill({
        status: 403,
        json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
      });
    } else if (added && method === "PUT") {
      added = { ...added, current_imei: IMEI, device_since: "2026-10-30T09:12:00Z" };
      await route.fulfill({ json: added });
    } else if (added) {
      added = { ...added, current_imei: null, device_since: null };
      await route.fulfill({ status: 204 });
    }
  });

  await page.getByRole("button", { name: "Add vehicle", exact: true }).click();
  const form = page.getByRole("dialog", { name: "Add a vehicle" });
  await form.getByLabel("Vehicle plate (like KDM 295M)").fill(" kdm295m ");
  await form.getByRole("button", { name: "Add vehicle", exact: true }).click();

  const details = page.getByRole("dialog", { name: "KDM 295M" });
  const tracker = details.getByRole("region", { name: "Tracker" });
  await tracker.getByLabel("Tracker IMEI").fill(IMEI);
  await tracker.getByRole("button", { name: "Link tracker", exact: true }).click();
  await expect(
    tracker.getByText(`From now tracker ${IMEI} tracks KDM 295M.`, { exact: false }),
  ).toBeVisible();
  await tracker.getByRole("button", { name: "Confirm link", exact: true }).click();
  await tracker.getByLabel("Code from your email").fill("123456");
  await tracker.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(details.getByText(IMEI, { exact: true })).toBeVisible();

  await tracker.getByRole("button", { name: "Unlink tracker", exact: true }).click();
  await expect(tracker.getByText(/From now KDM 295M is not tracked/)).toBeVisible();
  await tracker.getByRole("button", { name: "Confirm unlink", exact: true }).click();
  await expect(tracker.getByRole("button", { name: "Link tracker", exact: true })).toBeVisible();
  await expect(details.getByText("No tracker linked", { exact: true })).toBeVisible();

  const link = { method: "PUT", path: TRACKER, body: { imei: IMEI } };
  expect(writes).toEqual([
    { method: "POST", path: "/fleet/vehicles", body: { plate: "kdm295m", model: null } },
    link,
    { method: "POST", path: "/auth/step-up/send", body: {} },
    { method: "POST", path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    link,
    { method: "DELETE", path: TRACKER, body: null },
  ]);
  await page.screenshot({ path: info.outputPath("vehicles.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});
