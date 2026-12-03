import { expect, type Page, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ROUTES =
  /\/api\/(?:auth\/me|rada\/staff\/noise-visibility(?:\/fleets\/[0-9a-f-]+)?)(?:\?.*)?$/;
const KINDS = ["loop", "garage", "car_wash", "fuel", "positioning"] as const;

type Kind = (typeof KINDS)[number];

const refusal = (status: number, code: string) => ({
  status,
  json: { error: { code, status, request_id: "req-noise" } },
});

const office = (permissions: readonly string[]) => ({
  ...fixtures.actors.office,
  permissions: [...fixtures.actors.office.permissions, ...permissions],
});

async function serve(
  page: Page,
  actor: unknown,
  { refuseSave = false }: { refuseSave?: boolean } = {},
) {
  const platform: Partial<Record<Kind, boolean>> = {};
  const fleet: Partial<Record<Kind, boolean | null>> = {};
  const saves: { method: string; path: string; body: unknown }[] = [];
  const layers = (forFleet: boolean) => ({
    items: KINDS.map((kind) => ({
      kind,
      platform: platform[kind] ?? false,
      fleet: forFleet ? (fleet[kind] ?? null) : null,
      owner: forFleet && kind === "fuel" ? true : null,
      shown:
        (forFleet && kind === "fuel") ||
        (forFleet ? (fleet[kind] ?? platform[kind] ?? false) : (platform[kind] ?? false)),
    })),
  });
  await page.route(ROUTES, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/auth/me") {
      await route.fulfill({ json: actor });

      return;
    }
    const path = url.pathname.replace(/^\/api\/rada/, "");
    const forFleet = path.includes("/fleets/");
    if (request.method() === "PATCH") {
      const body = request.postDataJSON() as { kind: Kind; shown: boolean | null };
      saves.push({ method: request.method(), path, body });
      if (refuseSave) {
        await route.fulfill(refusal(403, "permission_denied"));

        return;
      }
      if (forFleet) {
        fleet[body.kind] = body.shown;
      } else {
        platform[body.kind] = body.shown === true;
      }
    }
    await route.fulfill({ json: layers(forFleet) });
  });

  return saves;
}

test("office staff set what every fleet sees, with no email code check", async ({ page }, info) => {
  const app = new Workspace(page, "office");
  await app.open("/noise-visibility");
  const saves = await serve(page, office(["platform_settings"]));
  await page.reload();

  await expect(page.getByRole("heading", { name: "What every fleet sees listed." })).toBeVisible();
  await expect(page.getByText("are never trips")).toBeVisible();
  const fuel = page.getByRole("combobox", { name: "For every fleet: Fuel" });
  await expect(fuel).toHaveValue("hide");

  await fuel.selectOption("show");
  await expect(fuel).toHaveValue("show");
  expect(saves).toEqual([
    { method: "PATCH", path: "/staff/noise-visibility", body: { kind: "fuel", shown: true } },
  ]);
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await page.setViewportSize({ width: 1366, height: 800 });
  await page.screenshot({ path: info.outputPath("office-noise-1366.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: info.outputPath("office-noise-390.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("a refused save leaves the choice as it was and says why", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/noise-visibility");
  await serve(page, office(["platform_settings"]), { refuseSave: true });
  await page.reload();

  const fuel = page.getByRole("combobox", { name: "For every fleet: Fuel" });
  await expect(fuel).toHaveValue("hide");
  await fuel.selectOption("show");
  await expect(
    page.getByRole("region", { name: "Default for every fleet" }).getByRole("alert"),
  ).toBeVisible();
  await expect(fuel).toHaveValue("hide");
  expect(app.errors).toEqual([]);
});

test("office staff without the permission do not get the section", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/noise-visibility");
  await serve(page, office([]));
  await page.reload();

  await expect(page.getByRole("combobox", { name: "For every fleet: Fuel" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Other movements" })).toHaveCount(0);
});

test("the customer panel sets one fleet and shows the owner's choice beside it", async ({
  page,
}, info) => {
  const app = new Workspace(page, "office");
  await app.open("/customers");
  const saves = await serve(page, office(["platform_settings"]));
  await page.reload();

  const customer = fixtures.data.customers[0];
  await page.getByRole("button", { name: customer.name }).first().click();
  const panel = page.getByRole("region", { name: "Other movements for this fleet" });
  await expect(panel.getByText("Follows the office").first()).toBeVisible();
  const row = panel.getByRole("row", { name: /Fuel/ });
  await expect(row.getByRole("cell", { name: "Shown" }).first()).toBeVisible();

  const loops = panel.getByRole("combobox", { name: "For this fleet: Stage loops" });
  await expect(loops).toHaveValue("follow");
  await loops.selectOption("show");
  await expect(loops).toHaveValue("show");
  await loops.selectOption("follow");
  await expect(loops).toHaveValue("follow");
  expect(saves.map((save) => save.body)).toEqual([
    { kind: "loop", shown: true },
    { kind: "loop", shown: null },
  ]);
  expect(saves[0]?.path).toBe(`/staff/noise-visibility/fleets/${customer.id}`);

  await page.setViewportSize({ width: 1366, height: 800 });
  await page.screenshot({ path: info.outputPath("office-fleet-noise-1366.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: info.outputPath("office-fleet-noise-390.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});
