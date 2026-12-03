import { expect, type Page, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const FLEET_SIZE = 150;
const FAR_PLATE = "KDT 150X";

const [template] = fixtures.data.vehicles;

const vehicles = Array.from({ length: FLEET_SIZE }, (_, index) => {
  const { tenant_id, ...vehicle } = template ?? ({} as NonNullable<typeof template>);
  void tenant_id;

  return {
    ...vehicle,
    id: `00000000-0000-4000-8000-${String(index + 1).padStart(12, "0")}`,
    plate: `KDT ${String(index + 1).padStart(3, "0")}X`,
  };
});

const pagesOf = (page: Page, title: string) =>
  page.getByRole("navigation", { name: `${title} pages` });

async function serveVehicles(page: Page) {
  const asked: URLSearchParams[] = [];
  await page.route("**/api/rada/fleet/vehicles?*", async (route) => {
    const query = new URL(route.request().url()).searchParams;
    asked.push(query);
    const part = (query.get("q") ?? "").replaceAll(" ", "").toUpperCase();
    const found = vehicles.filter((row) => row.plate.replaceAll(" ", "").includes(part));
    const offset = Number(query.get("offset") ?? 0);
    const limit = Number(query.get("limit") ?? 200);
    await route.fulfill({
      json: { items: found.slice(offset, offset + limit), total: found.length },
    });
  });

  return asked;
}

test("a long fleet opens any page, changes how many rows it shows and is searchable", async ({
  page,
}, info) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  const asked = await serveVehicles(page);
  await page.reload();

  const pages = pagesOf(page, "Vehicles");
  await expect(page.getByText(`Showing 1–25 of ${FLEET_SIZE}`, { exact: true })).toBeVisible();
  await expect(pages.getByRole("button", { name: "Page 1", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );

  await pages.getByRole("button", { name: "Page 6", exact: true }).click();
  await expect(page.getByText(`Showing 126–150 of ${FLEET_SIZE}`, { exact: true })).toBeVisible();
  expect(asked.at(-1)?.get("offset")).toBe("125");
  await expect(pages.getByRole("button", { name: "Next page", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: FAR_PLATE, exact: true })).toBeVisible();

  await pages.getByLabel("Rows per page").selectOption("10");
  await expect(page.getByText(`Showing 1–10 of ${FLEET_SIZE}`, { exact: true })).toBeVisible();
  expect(asked.at(-1)?.get("limit")).toBe("10");
  expect(asked.at(-1)?.has("offset")).toBe(false);
  await expect(pages.getByRole("button", { name: "Page 15", exact: true })).toBeVisible();

  await pages.getByRole("button", { name: "Page 2", exact: true }).click();
  await expect(page.getByText(`Showing 11–20 of ${FLEET_SIZE}`, { exact: true })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: info.outputPath("pager-390.png"), fullPage: true });
  await page.setViewportSize({ width: 1366, height: 800 });
  await page.screenshot({ path: info.outputPath("pager-1366.png"), fullPage: true });

  await page.getByRole("textbox", { name: "Search Vehicles" }).fill("150");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("Showing 1–1 of 1", { exact: true })).toBeVisible();
  expect(asked.at(-1)?.get("q")).toBe("150");
  expect(asked.at(-1)?.has("offset")).toBe(false);
  await expect(page.getByRole("button", { name: FAR_PLATE, exact: true })).toBeVisible();
  expect(app.errors).toEqual([]);
});

test("the last page moves back when the list has shrunk", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/fleet");
  const asked = await serveVehicles(page);
  await page.reload();
  const pages = pagesOf(page, "Vehicles");
  await expect(pages.getByRole("button", { name: "Page 6", exact: true })).toBeVisible();

  await page.route("**/api/rada/fleet/vehicles?*", async (route) => {
    const query = new URL(route.request().url()).searchParams;
    asked.push(query);
    const offset = Number(query.get("offset") ?? 0);
    await route.fulfill({ json: { items: vehicles.slice(offset, 30).slice(0, 25), total: 30 } });
  });
  await pages.getByRole("button", { name: "Page 6", exact: true }).click();
  await expect(page.getByText("Showing 26–30 of 30", { exact: true })).toBeVisible();
  expect(asked.at(-1)?.get("offset")).toBe("25");
  expect(app.errors).toEqual([]);
});

test("an owner finds any vehicle's other movements, past the first hundred", async ({
  page,
}, info) => {
  const app = new Workspace(page);
  await app.open("/trips");
  await serveVehicles(page);
  const day: string[] = [];
  await page.route("**/api/rada/fleet/noise-runs/visibility", (route) =>
    route.fulfill({
      json: {
        items: [
          { kind: "loop", shown: true, owner: true },
          { kind: "garage", shown: false, owner: null },
          { kind: "car_wash", shown: false, owner: null },
          { kind: "fuel", shown: false, owner: null },
          { kind: "positioning", shown: false, owner: null },
        ],
      },
    }),
  );
  await page.route("**/api/rada/fleet/noise-runs?*", (route) => {
    const query = new URL(route.request().url()).searchParams;
    day.push(query.get("vehicle_id") ?? "");

    return route.fulfill({
      json: {
        vehicle_id: query.get("vehicle_id"),
        items: [
          {
            kind: "loop",
            place: "Demo Stage",
            started_at: "2026-11-05T08:15:00+03:00",
            ended_at: "2026-11-05T08:50:00+03:00",
            loops: 3,
            distance_m: 6200,
          },
        ],
      },
    });
  });
  await page.reload();

  const search = page.getByRole("textbox", { name: "Search Movements by vehicle" });
  await expect(search).toBeVisible();
  await search.fill(FAR_PLATE.toLowerCase().replace(" ", ""));
  await search.press("Enter");
  await page.getByRole("button", { name: FAR_PLATE, exact: true }).click();

  const dialog = page.getByRole("dialog", { name: `${FAR_PLATE}: other movements` });
  await expect(dialog.getByRole("cell", { name: "Demo Stage" })).toBeVisible();
  expect(day).toEqual([vehicles.at(-1)?.id]);
  await page.screenshot({ path: info.outputPath("owner-noise-vehicle.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("a list that only knows its next page still reopens every page it reached", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/alerts");
  const [alert] = fixtures.data.alerts;
  const asked: (string | null)[] = [];
  await page.route("**/api/rada/alerts?*", async (route) => {
    const query = new URL(route.request().url()).searchParams;
    asked.push(query.get("cursor"));
    const start = Number(query.get("cursor") ?? 0);
    const limit = Number(query.get("limit"));
    await route.fulfill({
      json: {
        items: Array.from({ length: limit }, (_, index) => ({
          ...alert,
          id: `00000000-0000-4000-9000-${String(start + index + 1).padStart(12, "0")}`,
        })),
        next_cursor: String(start + limit),
      },
    });
  });
  await page.reload();

  const pages = pagesOf(page, "Fleet alerts");
  await pages.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByText("Page 2", { exact: true })).toBeVisible();
  await pages.getByRole("button", { name: "Page 3", exact: true }).click();
  await expect(page.getByText("Page 3", { exact: true })).toBeVisible();
  await pages.getByRole("button", { name: "Page 1", exact: true }).click();
  await expect(page.getByText("Page 1", { exact: true })).toBeVisible();
  await pages.getByRole("button", { name: "Page 3", exact: true }).click();
  await expect(page.getByText("Page 3", { exact: true })).toBeVisible();
  expect(asked.filter(Boolean)).toEqual(["25", "50", "50"]);
  expect(app.errors).toEqual([]);
});

test("the team, which the API sends whole, pages through its rows without asking again", async ({
  page,
}) => {
  const app = new Workspace(page, "owner");
  await app.open("/team");
  const [member] = fixtures.data.members;
  let asked = 0;
  await page.route("**/api/rada/team/members", async (route) => {
    asked += 1;
    await route.fulfill({
      json: {
        items: Array.from({ length: 30 }, (_, index) => ({
          ...member,
          user_id: `00000000-0000-4000-a000-${String(index + 1).padStart(12, "0")}`,
          name: `Demo Person ${String(index + 1).padStart(3, "0")}`,
        })),
      },
    });
  });
  await page.reload();

  await expect(page.getByText("Showing 1–25 of 30", { exact: true })).toBeVisible();
  const askedOnOpening = asked;
  const pages = pagesOf(page, "People on this account");
  await pages.getByRole("button", { name: "Page 2", exact: true }).click();
  await expect(page.getByText("Showing 26–30 of 30", { exact: true })).toBeVisible();
  await expect(page.getByText("Demo Person 030", { exact: true })).toBeVisible();
  expect(asked).toBe(askedOnOpening);
  expect(app.errors).toEqual([]);
});
