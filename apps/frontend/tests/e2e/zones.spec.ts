import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ZONE_ROUTES =
  /\/api\/rada\/(?:fleet\/zones(?:\/draft(?:\/zones(?:\/[0-9a-f-]+)?|\/publish)?)?|auth\/step-up(?:\/send)?)$/;
const DRAFT_ID = "00000000-0000-4000-8000-000000000360";

interface Zone {
  id: string;
  name: string;
  aliases: string[];
  lat: number;
  lon: number;
  radius_m: number;
  main: boolean;
}

test("an owner drafts a terminus on the zones screen and publishes it after a texted code", async ({
  page,
}, info) => {
  const app = new Workspace(page);
  await app.open("/zones");
  const zones: Zone[] = fixtures.data.zones.map(({ zone_set_id, ...zone }) => {
    void zone_set_id;

    return { ...zone, id: zone.id.replace(/030(\d)$/, "031$1") };
  });
  let revision = 1;
  let opened = false;
  let published: { version: number; items: Zone[] } | null = null;
  let steppedUp = false;
  let racedOnce = false;
  const tag = () => revision.toString(16).padStart(32, "0");
  const draft = () => ({
    zone_set: { id: DRAFT_ID, zones: zones.length, created_at: "2026-10-30T09:00:00Z", tag: tag() },
    items: zones,
  });
  const writes: { path: string; body: unknown }[] = [];
  await page.route(ZONE_ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (request.method() === "GET") {
      if (path === "/fleet/zones/draft") {
        await route.fulfill({
          json: opened && !published ? draft() : { zone_set: null, items: [] },
        });
      } else if (path === "/fleet/zones" && published) {
        await route.fulfill({
          json: {
            zone_set: {
              id: DRAFT_ID,
              version: published.version,
              published_at: "2026-10-30T09:10:00Z",
              zones: published.items.length,
            },
            items: published.items,
          },
        });
      } else {
        await route.fallback();
      }

      return;
    }
    const body: unknown = request.postDataJSON();
    writes.push({ path, body });
    if (path === "/fleet/zones/draft") {
      opened = true;
      await route.fulfill({ json: draft() });
    } else if (path === "/fleet/zones/draft/zones") {
      const zone = {
        id: "00000000-0000-4000-8000-000000000320",
        aliases: [],
        ...(body as Omit<Zone, "id" | "aliases">),
      };
      zones.push(zone);
      revision += 1;
      await route.fulfill({ status: 201, json: zone });
    } else if (path === "/fleet/zones/draft/publish" && !racedOnce) {
      racedOnce = true;
      zones.push({
        id: "00000000-0000-4000-8000-000000000321",
        name: "Ngara",
        lat: -1.274,
        lon: 36.823,
        radius_m: 200,
        main: false,
        aliases: [],
      });
      revision += 1;
      await route.fulfill({
        status: 409,
        json: { error: { code: "draft_changed", status: 409, request_id: "e2e-draft-changed" } },
      });
    } else if (path === "/fleet/zones/draft/publish" && !steppedUp) {
      await route.fulfill({
        status: 403,
        json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
      });
    } else if (path === "/fleet/zones/draft/publish") {
      published = { version: 4, items: [...zones] };
      await route.fulfill({
        json: {
          id: DRAFT_ID,
          version: 4,
          published_at: "2026-10-30T09:10:00Z",
          zones: zones.length,
        },
      });
    } else if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-10-30T09:15:00Z" } });
    }
  });

  await page.getByRole("button", { name: "Edit zones", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Draft", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Add a zone", exact: true }).click();
  const form = page.getByRole("form", { name: "Zone" });
  await form.getByLabel("Name").fill("Parklands");
  await form.getByLabel("Latitude").fill("-1.2676");
  await form.getByLabel("Longitude").fill("36.8108");
  await form.getByLabel("Radius in metres").fill("300");
  await form.getByLabel("Terminus").check();
  await form.getByRole("button", { name: "Add zone", exact: true }).click();
  await expect(page.getByRole("button", { name: "Parklands", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Publish draft", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Publish version 4" });
  await expect(dialog.getByText("Termini: CBD, Parklands.", { exact: false })).toBeVisible();
  await dialog.getByRole("button", { name: "Publish version 4", exact: true }).click();
  await expect(dialog.getByText(/The draft changed since it was shown/)).toBeVisible();
  await expect(dialog.getByText(/These 5 zones become version 4/)).toBeVisible();
  await dialog.getByRole("button", { name: "Publish version 4", exact: true }).click();
  await dialog.getByLabel("Code from your email").fill("123456");
  await dialog.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(page.getByText("Version 4 is live with 5 zones.", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit zones", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Parklands", exact: true })).toBeVisible();

  const parklands = { name: "Parklands", lat: -1.2676, lon: 36.8108, radius_m: 300, main: true };
  expect(writes).toEqual([
    { path: "/fleet/zones/draft", body: {} },
    { path: "/fleet/zones/draft/zones", body: parklands },
    { path: "/fleet/zones/draft/publish", body: { tag: (2).toString(16).padStart(32, "0") } },
    { path: "/fleet/zones/draft/publish", body: { tag: (3).toString(16).padStart(32, "0") } },
    { path: "/auth/step-up/send", body: {} },
    { path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { path: "/fleet/zones/draft/publish", body: { tag: (3).toString(16).padStart(32, "0") } },
  ]);
  await page.screenshot({ path: info.outputPath("zones.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});
