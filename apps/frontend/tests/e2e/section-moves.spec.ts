import { expect, type Page, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const OTHER_BUSINESS = "00000000-0000-4000-8000-0000000000b2";

const sidebar = (page: Page) => page.locator(".portal-sidebar");
const menuLink = (page: Page, name: string) =>
  page
    .getByRole("navigation", { name: "Main", exact: true })
    .getByRole("link", { name, exact: true });

for (const { kind, start, stops } of [
  { kind: "owner", start: "/fleet", stops: ["Trips", "Alerts", "Vehicles"] },
  { kind: "office", start: "/customers", stops: ["Devices", "Staff", "Customers"] },
] as const) {
  test(`${kind}: the sidebar stays on screen while a link changes the page`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 420 });
    const app = new Workspace(page, kind);
    await app.open(start);
    await sidebar(page).evaluate((node) => {
      node.setAttribute("data-first", "yes");
      new MutationObserver(() => {
        if (!node.isConnected) {
          document.documentElement.setAttribute("data-sidebar-lost", "yes");
        }
      }).observe(document.body, { childList: true, subtree: true });
    });
    for (const name of stops) {
      await page.evaluate(() => {
        window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "instant" });
      });
      await menuLink(page, name).click();
      await expect(menuLink(page, name)).toHaveAttribute("aria-current", "page");
      await expect(page.locator(".portal-content .loading-area")).toHaveCount(0);
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
    }
    await expect(sidebar(page)).toHaveAttribute("data-first", "yes");
    await expect(page.locator("html")).not.toHaveAttribute("data-sidebar-lost", "yes");
    expect(app.errors).toEqual([]);
  });

  test(`${kind}: the next link after the session ended leads to sign-in`, async ({ page }) => {
    const app = new Workspace(page, kind);
    await app.open(start);
    await page.route("**/api/auth/*", (route) =>
      route.fulfill({
        status: 401,
        json: { error: { code: "unauthenticated", status: 401, request_id: "e2e-ended" } },
      }),
    );
    await menuLink(page, stops[0]).click();
    await expect(sidebar(page)).toHaveCount(0);
    await expect(page.getByRole("heading", { name: /sign in|welcome/i }).first()).toBeVisible();
  });
}

test("going back to a page of another business opens that business", async ({ page }) => {
  const app = new Workspace(page);
  const own = fixtures.actors.owner;
  await app.open("/fleet");
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      json: {
        ...own,
        tenant_id: route.request().headers()["x-rada-tenant"] ?? own.tenant_id,
        memberships: [...own.memberships, { ...own.memberships[0], tenant_id: OTHER_BUSINESS }],
      },
    }),
  );
  const business = page.getByLabel("Select business", { exact: true });
  await page.goto(`/fleet?tenant=${OTHER_BUSINESS}`);
  await expect(business).toHaveValue(OTHER_BUSINESS);
  await menuLink(page, "Trips").click();
  await expect(menuLink(page, "Trips")).toHaveAttribute("aria-current", "page");
  await business.selectOption(own.tenant_id);
  await expect(business).toHaveValue(own.tenant_id);
  const asked = page.waitForRequest(
    (request) =>
      request.url().includes("/api/rada/fleet/vehicles") &&
      request.headers()["x-rada-tenant"] === OTHER_BUSINESS,
  );
  await page.goBack();
  await asked;
  await expect(business).toHaveValue(OTHER_BUSINESS);
  expect(app.errors).toEqual([]);
});
