import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ROUTES =
  /\/api\/(?:auth\/me|rada\/(?:staff\/alert-rules|auth\/step-up(?:\/send)?))(?:\?.*)?$/;
const PEER = "7d1c5a2e-0000-4000-8000-000000000002";
const FACTOR = "Alert when a vehicle has waited longer than this share of the usual wait";
const LOOKBACK = "Learn the usual wait from the last";

const SEED = {
  version: 1,
  tracker_silent_minutes: 30,
  tracker_parked_minutes: 180,
  tracker_power_lost_volts: 6,
  idle_factor_pct: 200,
  idle_min_minutes: 30,
  idle_min_samples: 10,
  idle_lookback_days: 28,
  idle_day_start: "05:00",
  idle_day_end: "20:00",
  updated_at: "2026-11-24T06:00:00Z",
  updated_by: null as string | null,
};
type Rules = typeof SEED;
type Change = Omit<Rules, "version" | "updated_at" | "updated_by"> & { expected_version: number };

const office = (permissions: readonly string[]) => ({
  ...fixtures.actors.office,
  permissions: [...fixtures.actors.office.permissions, ...permissions],
});

const refuse = (status: number, code: string) => ({
  status,
  json: { error: { code, status, request_id: `e2e-${code}` } },
});

const THRESHOLDS = [
  "tracker_silent_minutes",
  "tracker_parked_minutes",
  "tracker_power_lost_volts",
  "idle_factor_pct",
  "idle_min_minutes",
  "idle_min_samples",
  "idle_lookback_days",
  "idle_day_start",
  "idle_day_end",
] as const;

const thresholds = (from: Partial<Rules>) =>
  Object.fromEntries(THRESHOLDS.map((name) => [name, from[name]])) as Omit<
    Change,
    "expected_version"
  >;

const sent = (rules: Rules, changes: Partial<Change>): Change => ({
  expected_version: rules.version,
  ...thresholds(rules),
  ...changes,
});

test("office staff change the alert rules over the version read, after a step-up", async ({
  page,
}, info) => {
  const app = new Workspace(page, "office");
  await app.open("/alert-rules");
  const actor = office(["platform_settings"]);
  let rules: Rules = SEED;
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
      await route.fulfill({ json: rules });

      return;
    }
    const body = request.postDataJSON() as Change;
    writes.push({ method: request.method(), path, body });
    if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else if (path === "/auth/step-up") {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-11-24T09:05:00Z" } });
    } else if (!steppedUp) {
      await route.fulfill(refuse(403, "step_up_required"));
    } else if (!raced) {
      raced = true;
      rules = { ...rules, version: 2, tracker_silent_minutes: 40, updated_by: PEER };
      await route.fulfill(refuse(409, "rules_stale"));
    } else if (body.expected_version !== rules.version) {
      await route.fulfill(refuse(409, "rules_stale"));
    } else if (body.idle_lookback_days === 90) {
      await route.fulfill(refuse(400, "rules_invalid"));
    } else {
      rules = {
        ...rules,
        ...thresholds(body),
        version: rules.version + 1,
        updated_by: actor.user_id,
        updated_at: "2026-11-24T09:00:00Z",
      };
      await route.fulfill({ json: rules });
    }
  });
  await page.reload();

  await expect(page.getByRole("heading", { name: "Alert rules" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "In force: version 1" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Tracker silent" })).toContainText("30 minutes");
  await expect(page.getByRole("region", { name: "Tracker silent" })).toContainText("6 volts");
  await expect(page.getByRole("region", { name: "Idle at a terminus" })).toContainText("200 %");
  await expect(page.getByRole("region", { name: "Idle at a terminus" })).toContainText("05:00");

  await page.getByRole("button", { name: "Change the rules", exact: true }).click();
  const factor = page.getByLabel(FACTOR, { exact: false });
  await expect(factor).toHaveValue("200");
  await factor.fill("250");
  await page.getByRole("button", { name: "Save the alert rules", exact: true }).click();
  await page.getByLabel("Code from your email").fill("123456");
  await page.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(
    page.getByText("Someone changed the alert rules while you were editing."),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "In force: version 2" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Tracker silent" })).toContainText("40 minutes");

  await page.getByRole("button", { name: "Change the rules", exact: true }).click();
  await page.getByLabel(FACTOR, { exact: false }).fill("250");
  await page.getByRole("button", { name: "Save the alert rules", exact: true }).click();
  await expect(
    page.getByText("Saved. The alert jobs use the new rules", { exact: false }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "In force: version 3" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Idle at a terminus" })).toContainText("250 %");

  await page.getByRole("button", { name: "Change the rules", exact: true }).click();
  await page.getByRole("button", { name: "Save the alert rules", exact: true }).click();
  await expect(page.getByText("Nothing changed, so nothing was saved.")).toBeVisible();
  await page.getByLabel(FACTOR, { exact: false }).fill("99");
  await page.getByRole("button", { name: "Save the alert rules", exact: true }).click();
  await expect(page.getByText("between 100 and 1000 %", { exact: false })).toBeVisible();
  await page.getByLabel(FACTOR, { exact: false }).fill("250");
  await page.getByLabel(LOOKBACK, { exact: false }).fill("90");
  await page.getByRole("button", { name: "Save the alert rules", exact: true }).click();
  await expect(page.getByText("Rada refused this change", { exact: false })).toBeVisible();

  const v2 = { ...SEED, version: 2, tracker_silent_minutes: 40 };
  const v3 = { ...v2, version: 3, idle_factor_pct: 250 };
  expect(writes).toEqual([
    { method: "PUT", path: "/staff/alert-rules", body: sent(SEED, { idle_factor_pct: 250 }) },
    { method: "POST", path: "/auth/step-up/send", body: {} },
    { method: "POST", path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { method: "PUT", path: "/staff/alert-rules", body: sent(SEED, { idle_factor_pct: 250 }) },
    { method: "PUT", path: "/staff/alert-rules", body: sent(v2, { idle_factor_pct: 250 }) },
    { method: "PUT", path: "/staff/alert-rules", body: sent(v3, { idle_lookback_days: 90 }) },
  ]);

  await page.setViewportSize({ width: 1366, height: 800 });
  await page.screenshot({ path: info.outputPath("office-alert-rules-1366.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: info.outputPath("office-alert-rules-390.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("office staff without platform_settings do not get the alert rules", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/alert-rules");
  const actor = office([]);
  await page.route(ROUTES, (route) =>
    route.fulfill({
      json: { ...actor, permissions: actor.permissions.filter((p) => p !== "platform_settings") },
    }),
  );
  await page.reload();

  await expect(page.getByRole("link", { name: "Alert rules" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Change the rules" })).toHaveCount(0);
});
