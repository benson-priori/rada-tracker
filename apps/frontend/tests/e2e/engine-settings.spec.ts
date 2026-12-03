import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ROUTES =
  /\/api\/(?:auth\/me|rada\/(?:staff\/engine-thresholds|auth\/step-up(?:\/send)?))(?:\?.*)?$/;
const PEER = "7d1c5a2e-0000-4000-8000-000000000002";

const SEED = {
  version: 1,
  zone_debounce_pings: 2,
  stopped_below_kmh: 5,
  first_checkpoint_window_s: 600,
  confirm_travel_m: 1000,
  timeout_fallback_s: 10800,
  min_sats: 4,
  max_hdop: null,
  jump_kmh: 180,
  jump_min_m: 200,
  max_gap_s: 1800,
  stop_min_s: 20,
  checkpoint_radius_m: 100,
  checkpoint_ratio_completed: 0.8,
  duration_low_factor: 0.6,
  duration_high_factor: 2,
  km_range_fraction: 0.2,
  timeout_factor: 2,
  loop_max_m: 1500,
  loop_merge_s: 900,
  norm_band_hours: [5, 10, 16, 20],
  norm_min_trips: 5,
  arrive_min_stay_s: 0,
  arrive_stay_m: 50,
  park_radius_m: 0,
  edge_m: 0,
  note: "starting values from the state-machine study",
  created_by: null,
  created_at: "2026-11-01T06:00:00Z",
};

type Version = Omit<typeof SEED, "max_hdop" | "note" | "created_by"> & {
  max_hdop: number | null;
  note: string | null;
  created_by: string | null;
};

const office = (permissions: readonly string[]) => ({
  ...fixtures.actors.office,
  permissions: [...fixtures.actors.office.permissions, ...permissions],
});

const refuse = (status: number, code: string) => ({
  status,
  json: { error: { code, status, request_id: `e2e-${code}` } },
});

test("office staff change the engine settings over the version read, after a step-up, newest first", async ({
  page,
}, info) => {
  const app = new Workspace(page, "office");
  await app.open("/engine-settings");
  const actor = office(["engine_thresholds"]);
  const versions: Version[] = [
    { ...SEED, version: 2, min_sats: 5, note: "fewer drops", created_by: PEER },
    SEED,
  ];
  const add = (changes: Partial<Version>, by: string, note: string | null) =>
    versions.unshift({
      ...(versions[0] as Version),
      ...changes,
      version: (versions[0]?.version ?? 0) + 1,
      note,
      created_by: by,
      created_at: "2026-11-13T09:00:00Z",
    });
  let steppedUp = false;
  let raced = false;
  const writes: { method: string; path: string; body: unknown }[] = [];
  await page.route(ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (path === "/api/auth/me") {
      await route.fulfill({ json: actor });

      return;
    }
    if (request.method() === "GET") {
      await route.fulfill({ json: { items: versions, next_before: null } });

      return;
    }
    const body = request.postDataJSON() as {
      expected_version: number;
      changes: Partial<Version>;
      note?: string | null;
    };
    writes.push({ method: request.method(), path, body });
    if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else if (path === "/auth/step-up") {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-11-13T09:05:00Z" } });
    } else if (!steppedUp) {
      await route.fulfill(refuse(403, "step_up_required"));
    } else if (!raced) {
      raced = true;
      add({ jump_kmh: 160 }, PEER, null);
      await route.fulfill(refuse(409, "thresholds_stale"));
    } else if (body.expected_version !== versions[0]?.version) {
      await route.fulfill(refuse(409, "thresholds_stale"));
    } else if ((body.changes.min_sats ?? 0) < 0) {
      await route.fulfill(refuse(400, "thresholds_invalid"));
    } else {
      add(body.changes, actor.user_id, body.note ?? null);
      await route.fulfill({ json: { version: versions[0]?.version, changed: true } });
    }
  });
  await page.reload();

  await expect(page.getByRole("heading", { name: "Trip engine settings" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "In force: version 2" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Usual trip" })).toContainText("5, 10, 16, 20");
  const history = async () =>
    (await page.locator("ol > li > strong").allInnerTexts()).map((text) => text.trim());
  expect(await history()).toEqual(["Version 2", "Version 1"]);

  await page.getByRole("button", { name: "Change settings", exact: true }).click();
  const sats = page.getByLabel("Fewest satellites for a reading to be used", { exact: false });
  await expect(sats).toHaveValue("5");
  await sats.fill("6");
  await page.getByLabel("Why (optional, kept with the version)").fill("night drops");
  await page.getByRole("button", { name: "Save as a new version", exact: true }).click();
  await page.getByLabel("Code from your email").fill("123456");
  await page.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(
    page.getByText("Someone saved a newer version while you were editing."),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "In force: version 3" })).toBeVisible();

  await page.getByRole("button", { name: "Change settings", exact: true }).click();
  await page.getByLabel("Fewest satellites for a reading to be used", { exact: false }).fill("6");
  await page.getByRole("button", { name: "Save as a new version", exact: true }).click();
  await expect(page.getByText("Saved as a new version.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "In force: version 4" })).toBeVisible();
  expect(await history()).toEqual(["Version 4", "Version 3", "Version 2", "Version 1"]);

  await page.getByRole("button", { name: "Change settings", exact: true }).click();
  await page.getByRole("button", { name: "Save as a new version", exact: true }).click();
  await expect(page.getByText("Nothing changed, so no new version was saved.")).toBeVisible();
  const hours = page.getByLabel("Hours the day is split at for the usual trip", { exact: false });
  await hours.fill("5, 10, 16, 24");
  await page.getByRole("button", { name: "Save as a new version", exact: true }).click();
  await expect(page.getByText("up to 8 whole hours from 0 to 23", { exact: false })).toBeVisible();
  await hours.fill("5, 10, 16, 20");
  await page.getByLabel("Fewest satellites for a reading to be used", { exact: false }).fill("-1");
  await page.getByRole("button", { name: "Save as a new version", exact: true }).click();
  await expect(page.getByText("The engine refused this change", { exact: false })).toBeVisible();

  expect(writes).toEqual([
    {
      method: "PATCH",
      path: "/staff/engine-thresholds",
      body: { expected_version: 2, changes: { min_sats: 6 }, note: "night drops" },
    },
    { method: "POST", path: "/auth/step-up/send", body: {} },
    { method: "POST", path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    {
      method: "PATCH",
      path: "/staff/engine-thresholds",
      body: { expected_version: 2, changes: { min_sats: 6 }, note: "night drops" },
    },
    {
      method: "PATCH",
      path: "/staff/engine-thresholds",
      body: { expected_version: 3, changes: { min_sats: 6 } },
    },
    {
      method: "PATCH",
      path: "/staff/engine-thresholds",
      body: { expected_version: 4, changes: { min_sats: -1 } },
    },
  ]);

  await page.setViewportSize({ width: 1366, height: 800 });
  await page.screenshot({
    path: info.outputPath("office-engine-settings-1366.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: info.outputPath("office-engine-settings-390.png"),
    fullPage: true,
  });
  expect(app.errors).toEqual([]);
});

test("office staff without the permission do not get the screen", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/engine-settings");
  await page.route(ROUTES, (route) => route.fulfill({ json: office([]) }));
  await page.reload();

  await expect(page.getByRole("link", { name: "Trip engine settings" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Change settings" })).toHaveCount(0);
});
