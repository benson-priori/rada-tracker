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
  await expect(page.getByRole("button", { name: "Next →", exact: true })).toBeDisabled();
  await page.screenshot({ path: info.outputPath("fleet.png"), fullPage: true });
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
  await expect(page.getByRole("dialog").getByText("Authenticator", { exact: true })).toBeVisible();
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
  await app.openDetails(customer.name);
  await expect(
    page.getByRole("dialog").getByText("Owner reference", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Vehicle count", exact: true })).toHaveCount(
    0,
  );
  expect(app.errors).toEqual([]);
});

test("live navigation does not offer workflows without served endpoints", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  await expect(
    page
      .getByRole("navigation", { name: "Main", exact: true })
      .getByRole("link", { name: "Payments", exact: true }),
  ).toHaveCount(0);
  await page.goto("/money");
  await expect(
    page.getByRole("heading", { name: "This workflow is not available yet", exact: true }),
  ).toBeVisible();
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
  const unknown = await request.get("http://127.0.0.1:3000/api/rada/payments/hesabu");
  expect(unknown.status()).toBe(404);
});

test("untrusted API text remains text rather than executable markup", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  const attack = '<img src=x onerror="window.radaXss=true">';
  await page.route("**/api/rada/fleet/vehicles**", (route) =>
    route.fulfill({ json: { items: [{ ...first(fixtures.data.vehicles), model: attack }] } }),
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
      : route.fulfill({ json: { items: fixtures.data.vehicles } });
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
