import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

function first<T>(items: readonly T[]): T {
  const item = items[0];
  if (!item) {
    throw new Error("Missing test fixture");
  }

  return item;
}

test("fleet details render the HTTP projection without a tenant field or invented cursor", async ({
  page,
}, info) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  await app.openDetails(first(fixtures.data.vehicles).plate);
  await expect(page.getByRole("dialog").getByText("Tracker linked", { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog").getByText("Added to fleet", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect(page.getByRole("button", { name: "Next page", exact: true })).toBeDisabled();
  await page.screenshot({ path: info.outputPath("fleet.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("every page credits the source of its place names, at phone width too", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  const credit = page.getByRole("link", { name: "Place names © OpenStreetMap contributors" });
  await expect(credit).toBeVisible();
  await expect(credit).toHaveAttribute("href", "https://www.openstreetmap.org/copyright");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(credit).toBeVisible();
  expect(app.errors).toEqual([]);
});

test("reports use the 31-day contract and display paged vehicle details", async ({ page }) => {
  const app = new Workspace(page);
  const query = page.waitForRequest((request) =>
    request.url().includes("/reports/fleet-days?days=31"),
  );
  await app.open("/reports");
  await page.getByRole("button", { name: "31 days", exact: true }).click();
  const request = await query;
  expect(new URL(request.url()).searchParams.has("limit")).toBe(false);
  await expect(page.getByRole("heading", { name: "Vehicle breakdown" })).toBeVisible();
  await expect(page.getByRole("button", { name: "90 days", exact: true })).toHaveCount(0);
  expect(app.errors).toEqual([]);
});

test("arrows move a page one day at a time, Today returns, and nothing lies past the first entry or today", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/trips");
  const box = page.getByLabel("Operating day", { exact: true });
  const back = page.getByRole("button", { name: "One day back", exact: true });
  const forward = page.getByRole("button", { name: "One day forward", exact: true });
  const home = page.getByRole("button", { name: "Today", exact: true });
  const today = await box.inputValue();
  const daysBefore = (count: number) =>
    new Date(Date.parse(today) - count * 86_400_000).toISOString().slice(0, 10);
  await expect(forward).toBeDisabled();
  await expect(home).toBeDisabled();
  const asked = page.waitForRequest((request) => request.url().includes(`day=${daysBefore(1)}`));
  await back.click();
  await asked;
  await back.click();
  await expect(box).toHaveValue(daysBefore(2));
  await forward.click();
  await expect(box).toHaveValue(daysBefore(1));
  await home.click();
  await expect(box).toHaveValue(today);
  await box.fill("2026-10-01");
  await expect(back).toBeDisabled();
  await page.goto("/reports");
  const from = page.getByLabel("From", { exact: true });
  const wide = page.waitForRequest(
    (request) =>
      request.url().includes("/reports/fleet-days?") &&
      Number(new URL(request.url()).searchParams.get("days")) > 31,
  );
  await from.fill("2026-10-01");
  await wide;
  await expect(page.getByLabel("To", { exact: true })).toHaveValue(today);
  expect(app.errors).toEqual([]);
});

test("profile and session metadata are visible without exposing tokens", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/account");
  await expect(page.getByText("James Kamau", { exact: true })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Trusted until" })).toBeVisible();
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
  expect(app.errors).toEqual([]);
});

test("tracker details include SIM attestation and command history", async ({ page }, info) => {
  const app = new Workspace(page, "office");
  await app.open("/devices");
  await app.openDetails(first(fixtures.data.devices).imei);
  await expect(page.getByRole("dialog").getByText("Attested SIM", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("dialog").getByRole("cell", { name: "getinfo", exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: info.outputPath("tracker-details.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("rejected tracker attempts and staff authentication setup have their own views", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  await app.open("/devices");
  await page.getByRole("button", { name: "Rejected connections", exact: true }).click();
  await expect(page.getByRole("columnheader", { name: "Attempts", exact: true })).toBeVisible();
  await page
    .getByRole("navigation", { name: "Main", exact: true })
    .getByRole("link", { name: "Staff", exact: true })
    .click();
  await app.openDetails(first(fixtures.data.staff).name);
  await expect(page.getByRole("dialog").getByText("Password", { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog").getByText("Email", { exact: true })).toBeVisible();
  expect(app.errors).toEqual([]);
});

test("customer views show the actual fleet fields and status filter", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/customers");
  await page
    .getByRole("combobox", { name: "Account status", exact: true })
    .selectOption("suspended");
  const customer = fixtures.data.customers.find((row) => row.status === "suspended");
  if (!customer) {
    throw new Error("Missing suspended customer fixture");
  }
  const reads = Promise.all([
    page.waitForRequest((request) => request.url().endsWith(`/staff/fleets/${customer.id}`)),
    page.waitForRequest((request) =>
      request.url().endsWith(`/staff/users/${customer.owner_user_id}`),
    ),
  ]);
  await app.openDetails(`${customer.owner_name}, ${customer.name}`);
  await reads;
  const owner = fixtures.data.ownerUsers.find((row) => row.id === customer.owner_user_id);
  if (!owner) {
    throw new Error("Missing owner user fixture");
  }
  await expect(page.getByRole("dialog").getByText(owner.phone, { exact: true })).toBeVisible();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Reactivate fleet", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Vehicle count", exact: true })).toHaveCount(
    0,
  );
  expect(app.errors).toEqual([]);
});

test("office onboards an owner, then their fleet, and the fleet joins the list", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  await app.open("/customers");
  await page.getByRole("button", { name: "Onboard customer", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Create owner and continue", exact: true }).click();
  await expect(
    dialog.getByText("Enter the owner's name, mobile number and a valid email address."),
  ).toBeVisible();
  await dialog.getByLabel("Owner's full name").fill("  Wanjiru Kamau ");
  await dialog.getByLabel("Mobile number").fill("0712 000 111");
  await dialog.getByLabel("Email").fill("  Wanjiru@Example.Invalid ");
  const audit = await new AxeBuilder({ page })
    .include("dialog[open]")
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(audit.violations).toEqual([]);
  const ownerWrite = page.waitForRequest(
    (request) => request.method() === "POST" && request.url().endsWith("/api/rada/staff/users"),
  );
  await dialog.getByRole("button", { name: "Create owner and continue", exact: true }).click();
  expect((await ownerWrite).postDataJSON()).toEqual({
    kind: "owner_user",
    name: "Wanjiru Kamau",
    phone: "0712 000 111",
    email: "wanjiru@example.invalid",
  });
  await expect(dialog.getByText("Step 2 of 2: the fleet.")).toBeVisible();
  await dialog.getByLabel("Business type").selectOption("sacco");
  await dialog.getByLabel("Fleet name").fill("Githurai Line");
  const fleetWrite = page.waitForRequest(
    (request) => request.method() === "POST" && request.url().endsWith("/api/rada/staff/fleets"),
  );
  await dialog.getByRole("button", { name: "Create fleet", exact: true }).click();
  expect((await fleetWrite).postDataJSON()).toEqual({
    kind: "sacco",
    name: "Githurai Line",
    owner_user_id: "00000000-0000-4000-8000-000000000611",
  });
  await expect(dialog.getByText("Onboarding complete.")).toBeVisible();
  await expect(dialog.getByText("+254712000111", { exact: true })).toBeVisible();
  await expect(dialog.getByText("wanjiru@example.invalid", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Done", exact: true }).click();
  // The office finds a customer by the person who owns it; the fleet rides along so one owner's several fleets
  // are still told apart.
  await expect(
    page.getByRole("button", { name: "Wanjiru Kamau, Githurai Line", exact: true }),
  ).toBeVisible();
  expect(app.errors).toEqual([]);
});

test("live navigation does not offer workflows without served endpoints", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/customers");
  await expect(
    page
      .getByRole("navigation", { name: "Main", exact: true })
      .getByRole("link", { name: "Packages", exact: true }),
  ).toHaveCount(0);
  await page.goto("http://127.0.0.1:3001/packages");
  await expect(
    page.getByRole("heading", { name: "This workflow is not available yet", exact: true }),
  ).toBeVisible();
});

test("the zones screen shows the published set the trips are recognised under", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/zones");
  await expect(
    page
      .getByRole("navigation", { name: "Main", exact: true })
      .getByRole("link", { name: "Zones", exact: true }),
  ).toBeVisible();
  await expect(page.getByText(/Version 3, published/)).toBeVisible();
  await expect(page.getByRole("cell", { name: first(fixtures.data.zones).name })).toBeVisible();
  await expect(page.getByRole("cell", { name: "Terminus", exact: true })).toHaveCount(
    fixtures.data.zones.filter((zone) => zone.main).length,
  );
  expect(app.errors).toEqual([]);
});

test("a narrow viewport remains usable and key content has no accessibility violations", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const app = new Workspace(page);
  await app.open("/fleet");
  await expect(page.getByLabel("Navigate", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("button", { name: first(fixtures.data.vehicles).plate, exact: true }),
  ).toBeVisible();
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(result.violations).toEqual([]);
  expect(app.errors).toEqual([]);
});

test("the real BFF rejects cross-origin mutations and unauthenticated reads", async ({
  request,
}) => {
  const forbidden = await request.post(
    "http://127.0.0.1:3000/api/rada/team/members/00000000-0000-4000-8000-000000000001",
    { headers: { Origin: "https://foreign.invalid", "X-Rada-Client": "web" }, data: {} },
  );
  expect(forbidden.status()).toBe(403);
  const unauthenticated = await request.get("http://127.0.0.1:3000/api/rada/fleet/vehicles");
  expect(unauthenticated.status()).toBe(401);
  const unknown = await request.get("http://127.0.0.1:3000/api/rada/telemetry/latest");
  expect(unknown.status()).toBe(404);
});

test("untrusted API text remains text rather than executable markup", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  const attack = '<img src=x onerror="window.radaXss=true">';
  await page.route("**/api/rada/fleet/vehicles**", (route) =>
    route.fulfill({
      json: { items: [{ ...first(fixtures.data.vehicles), model: attack }], total: 1 },
    }),
  );
  await page.reload();
  await expect(page.getByRole("cell", { name: attack, exact: true })).toBeVisible();
  expect(await page.evaluate(() => Object.hasOwn(window, "radaXss"))).toBe(false);
  expect(app.errors).toEqual([]);
});

test("a service failure clears private rows and a deliberate retry recovers", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  let attempts = 0;
  let failing = true;
  await page.route("**/api/rada/fleet/vehicles**", (route) => {
    attempts += 1;

    return failing
      ? route.fulfill({
          status: 503,
          headers: { "x-request-id": "fixture-outage" },
          json: { error: { code: "unavailable", status: 503, request_id: "fixture-outage" } },
        })
      : route.fulfill({
          json: { items: fixtures.data.vehicles, total: fixtures.data.vehicles.length },
        });
  });
  await page.reload();
  await expect(page.getByText("Reference: fixture-outage", { exact: true })).toBeVisible();
  expect(attempts).toBeGreaterThan(0);
  const beforeRetry = attempts;
  await expect(
    page.getByRole("button", { name: first(fixtures.data.vehicles).plate, exact: true }),
  ).toHaveCount(0);
  failing = false;
  await page.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(
    page.getByRole("button", { name: first(fixtures.data.vehicles).plate, exact: true }),
  ).toBeVisible();
  expect(attempts).toBeGreaterThan(beforeRetry);
  expect(app.errors).toEqual([]);
});

test("team access shows membership dates and open invitation scopes", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/team");
  await expect(page.getByRole("columnheader", { name: "Member since", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Open invitations", exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "+254700123456", exact: true })).toBeVisible();
  expect(app.errors).toEqual([]);
});

test("live alerts can be acknowledged and reviewed by status", async ({ page }, info) => {
  const app = new Workspace(page);
  const alert = fixtures.data.alerts.find((row) => row.status === "open");
  if (!alert) {
    throw new Error("Missing open alert fixture");
  }
  await app.open("/alerts");
  const row = page.getByRole("row").filter({ has: page.getByText(alert.title, { exact: true }) });
  await row.getByRole("button", { name: alert.title, exact: true }).click();
  await expect(page.getByRole("dialog").getByText("Occurrences", { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath("alert-details.png"), fullPage: true });
  await page.keyboard.press("Escape");
  await row.getByRole("button", { name: "Acknowledge", exact: true }).click();
  await expect(page.getByText(alert.title, { exact: true })).toHaveCount(0);
  await page
    .getByRole("combobox", { name: "Alert status", exact: true })
    .selectOption("acknowledged");
  await expect(page.getByText(alert.title, { exact: true })).toBeVisible();
  await expect(
    page
      .getByRole("row")
      .filter({ has: page.getByText(alert.title, { exact: true }) })
      .getByRole("button", { name: "Acknowledge", exact: true }),
  ).toBeDisabled();
  expect(app.errors).toEqual([]);
});

test("an uncertain alert acknowledgement requires a fresh read before another write", async ({
  page,
}) => {
  const app = new Workspace(page);
  const alert = fixtures.data.alerts.find((row) => row.status === "open");
  if (!alert) {
    throw new Error("Missing open alert fixture");
  }
  await app.open("/alerts");
  let writes = 0;
  await page.route("**/api/rada/alerts/*/acknowledge", (route) => {
    writes += 1;

    return route.fulfill({
      status: 503,
      headers: { "x-request-id": "uncertain-ack" },
      json: { error: { code: "unavailable", status: 503, request_id: "uncertain-ack" } },
    });
  });
  const row = page.getByRole("row").filter({ has: page.getByText(alert.title, { exact: true }) });
  await row.getByRole("button", { name: "Acknowledge", exact: true }).click();
  await expect(row.getByText("Reference: uncertain-ack", { exact: true })).toBeVisible();
  await expect(row.getByRole("button", { name: "Acknowledge", exact: true })).toBeDisabled();
  expect(writes).toBe(1);
  await row.getByRole("button", { name: "Try again", exact: true }).click();
  await expect(
    page
      .getByRole("row")
      .filter({ has: page.getByText(alert.title, { exact: true }) })
      .getByRole("button", { name: "Acknowledge", exact: true }),
  ).toBeEnabled();
  expect(writes).toBe(1);
  expect(app.errors).toEqual([]);
});

test("trips ask for one operating day and open a trip's details", async ({ page }) => {
  const app = new Workspace(page);
  const query = page.waitForRequest((request) => request.url().includes("/api/rada/trips?"));
  await app.open("/trips");
  const url = new URL((await query).url());
  expect(url.searchParams.get("day")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(url.searchParams.has("q")).toBe(false);
  const trip = first(fixtures.data.trips);
  const fresh = page.waitForRequest((request) => request.url().endsWith(`/trips/${trip.id}`));
  await page.getByRole("button", { name: trip.plate, exact: true }).first().click();
  await fresh;
  await expect(
    page.getByRole("dialog").getByText("Expected takings", { exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  const picked = page.waitForRequest((request) => request.url().includes("day=2026-10-27"));
  await page.getByLabel("Operating day", { exact: true }).fill("2026-10-27");
  await picked;
  const audit = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(audit.violations).toEqual([]);
  expect(app.errors).toEqual([]);
});

test("hesabu records cash for the day the server reported", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/money");
  const row = first(fixtures.data.hesabu);
  await expect(page.getByText("operating day 2026-10-27", { exact: false })).toBeVisible();
  await expect(
    page.getByText(first(fixtures.data.unmatched).trans_id, { exact: true }),
  ).toBeVisible();
  const audit = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(audit.violations).toEqual([]);
  await page
    .getByRole("row")
    .filter({ has: page.getByText(row.plate, { exact: true }) })
    .getByRole("button", { name: "Record cash", exact: true })
    .click();
  const write = page.waitForRequest(
    (request) =>
      request.method() === "PUT" && request.url().includes("/cash-handin?day=2026-10-27"),
  );
  await page.getByLabel("Total cash, KSh", { exact: true }).fill("1500");
  await page.getByRole("button", { name: "Save cash total", exact: true }).click();
  expect((await write).postDataJSON()).toEqual({ amount_cents: 150000, note: null, version: null });
  await expect(page.getByRole("dialog")).not.toBeVisible();
  expect(app.errors).toEqual([]);
});

test("an unmatched payment is assigned to a chosen trip with a reason", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/money");
  const payment = first(fixtures.data.unmatched);
  const trip = first(fixtures.data.trips);
  const trips = page.waitForRequest(
    (request) =>
      new URL(request.url()).pathname.endsWith("/trips") &&
      request.url().includes(`day=${payment.operating_day}`),
  );
  await page
    .getByRole("row")
    .filter({ has: page.getByText(payment.trans_id, { exact: true }) })
    .getByRole("button", { name: "Assign to trip", exact: true })
    .click();
  await trips;
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("radio", { checked: true })).toHaveCount(0);
  await dialog.getByRole("button", { name: "Assign to trip", exact: true }).click();
  await expect(dialog.getByText("Choose a trip and give a reason.", { exact: true })).toBeVisible();
  await dialog
    .getByRole("row")
    .filter({ has: page.getByText(trip.plate, { exact: true }) })
    .first()
    .getByRole("radio")
    .check();
  await dialog.getByLabel("Reason", { exact: true }).fill("  The conductor confirmed the payer  ");
  const audit = await new AxeBuilder({ page })
    .include("dialog[open]")
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(audit.violations).toEqual([]);
  const write = page.waitForRequest(
    (request) =>
      request.method() === "POST" && request.url().endsWith(`/payments/${payment.id}/assign`),
  );
  await dialog.getByRole("button", { name: "Assign to trip", exact: true }).click();
  expect((await write).postDataJSON()).toEqual({
    trip_id: trip.id,
    reason: "The conductor confirmed the payer",
  });
  await expect(dialog).not.toBeVisible();
  await expect(page.getByText(payment.trans_id, { exact: true })).not.toBeVisible();
  expect(app.errors).toEqual([]);
});

test("the overview draws the live map with trips on the road beside it", async ({ page }) => {
  const app = new Workspace(page);
  const styles: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/map-style") {
      styles.push(request.url());
    }
  });
  await app.open("/dashboard");
  const map = page.getByRole("region", { name: "Live map of your vehicles and zones" });
  await expect(map).toBeVisible();
  await expect(map.locator("canvas")).toBeVisible();
  await expect(page.getByRole("list", { name: "Map key" })).toContainText("Unverified position");
  expect(styles).toHaveLength(1);
  const trips = page.locator(".live-trip-row");
  await expect(page.getByRole("heading", { name: "On the road now", exact: true })).toBeVisible();
  await expect(trips.filter({ hasText: "KDC 903L" })).toContainText("CBD → Westlands");
  await expect(trips.filter({ hasText: first(fixtures.data.liveTrips).plate })).toContainText(
    "Kawangware",
  );
  expect(app.errors).toEqual([]);
});

test("the overview falls back to the schematic when the map style cannot load", async ({
  page,
}) => {
  const app = new Workspace(page);
  app.mapStyleStatus = 503;
  await app.open("/dashboard");
  await expect(
    page.getByRole("img", { name: "Schematic of the reported vehicle positions" }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Live map of your vehicles and zones" }),
  ).toHaveCount(0);
  expect(app.errors).toEqual([]);
});
