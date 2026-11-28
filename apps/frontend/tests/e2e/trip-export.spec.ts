import { readFile } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import exportFixture from "../fixtures/trip-export.json";
import { Workspace } from "./workspace";

const tenant = fixtures.actors.owner.tenant_id;

test("a complete CSV downloads with the fixed period, tenant context and safe filename", async ({
  page,
}, info) => {
  await page.addInitScript(() => {
    const revoked: string[] = [];
    const original = URL.revokeObjectURL.bind(URL);
    URL.revokeObjectURL = (url: string) => {
      revoked.push(url);
      Reflect.set(window, "__testRevokedUrls", revoked);
      original(url);
    };
  });
  const app = new Workspace(page);
  await app.open(`/reports?tenant=${tenant}`);
  let requested = "";
  await page.route("**/api/rada/reports/trips.csv?**", (route) => {
    requested = route.request().url();
    expect(route.request().headers()["x-rada-tenant"]).toBe(tenant);

    return route.fulfill({ contentType: "text/csv; charset=utf-8", body: exportFixture.csv });
  });
  await page.getByRole("button", { name: "Prepare trip CSV", exact: true }).click();
  const link = page.getByRole("link", { name: "Download CSV", exact: true });
  await expect(link).toBeVisible();
  const to = new URL(requested).searchParams.get("to");
  expect(to).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(new URL(requested).searchParams.get("days")).toBe("7");
  const event = page.waitForEvent("download");
  await link.click();
  const downloaded = await event;
  expect(downloaded.suggestedFilename()).toBe(`trips-${to}-7d.csv`);
  const file = await downloaded.path();
  if (!file) {
    throw new Error("The download did not complete");
  }
  expect((await readFile(file)).toString("utf8")).toBe(exportFixture.csv);
  const oldHref = await link.getAttribute("href");
  await page.getByRole("button", { name: "31 days", exact: true }).click();
  await expect(link).toHaveCount(0);
  if (!oldHref) {
    throw new Error("Missing prepared URL");
  }
  expect(
    await page.evaluate(() => {
      const revoked: unknown = Reflect.get(window, "__testRevokedUrls");

      return revoked;
    }),
  ).toContain(oldHref);
  await page.screenshot({ path: info.outputPath("trip-export.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("members without export permission cannot prepare a file", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/reports");
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      json: {
        ...fixtures.actors.owner,
        permissions: fixtures.actors.owner.permissions.filter(
          (permission) => permission !== "export",
        ),
      },
    }),
  );
  await page.reload();
  await expect(page.getByRole("heading", { name: "Vehicle breakdown" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Prepare trip CSV", exact: true })).toHaveCount(0);
});

test("cancelling preparation prevents a late response from creating a download", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/reports");
  let finish: (() => void) | undefined;
  const released = new Promise<void>((resolve) => {
    finish = resolve;
  });
  await page.route("**/api/rada/reports/trips.csv?**", async (route) => {
    await released;
    await route.fulfill({ contentType: "text/csv", body: exportFixture.csv });
  });
  const requested = page.waitForRequest((request) => request.url().includes("/reports/trips.csv?"));
  await page.getByRole("button", { name: "Prepare trip CSV", exact: true }).click();
  await requested;
  await expect(page.getByRole("button", { name: "Preparing CSV…", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Cancel export", exact: true }).click();
  finish?.();
  await expect(page.getByRole("button", { name: "Prepare trip CSV", exact: true })).toBeEnabled();
  await expect(page.getByRole("link", { name: "Download CSV", exact: true })).toHaveCount(0);
});

test("a refused export shows its reference and no download; recovery remains accessible", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/reports");
  await page.route("**/api/rada/reports/trips.csv?**", (route) =>
    route.fulfill({
      status: 403,
      json: { error: { code: "permission_denied", status: 403, request_id: "export-denied" } },
    }),
  );
  await page.getByRole("button", { name: "Prepare trip CSV", exact: true }).click();
  await expect(
    page.getByText("You do not have permission to do that.", { exact: false }),
  ).toBeVisible();
  await expect(page.getByText("Reference:", { exact: false })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Download CSV", exact: true })).toHaveCount(0);
  await page.route("**/api/rada/reports/trips.csv?**", (route) =>
    route.fulfill({ contentType: "text/csv", body: exportFixture.csv }),
  );
  await page.getByRole("button", { name: "Prepare trip CSV", exact: true }).click();
  await expect(page.getByRole("link", { name: "Download CSV", exact: true })).toBeVisible();
  expect(
    (
      await new AxeBuilder({ page })
        .include("main")
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
});

test("one end date drives the chart, the vehicle report and the export, and a future day is refused", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/reports");
  const picker = page.getByLabel("Period ending", { exact: true });
  await expect(picker).toHaveAttribute("max", await picker.inputValue());
  const asked = (resource: string) =>
    page.waitForRequest(
      (request) =>
        request.url().includes(`/reports/${resource}?`) &&
        new URL(request.url()).searchParams.get("to") === "2026-10-20",
    );
  const chart = asked("fleet-days");
  const vehicles = asked("vehicle-days");
  await picker.fill("2026-10-20");
  await Promise.all([chart, vehicles]);
  let exported = "";
  await page.route("**/api/rada/reports/trips.csv?**", (route) => {
    exported = route.request().url();

    return route.fulfill({ contentType: "text/csv", body: exportFixture.csv });
  });
  await page.getByRole("button", { name: "Prepare trip CSV", exact: true }).click();
  await expect(page.getByRole("link", { name: "Download CSV", exact: true })).toBeVisible();
  expect(new URL(exported).searchParams.get("to")).toBe("2026-10-20");
  await picker.fill("2999-01-01");
  await expect(picker).toHaveValue("2026-10-20");
  expect(app.errors).toEqual([]);
});

async function signIn(request: APIRequestContext) {
  const response = await request.post("http://127.0.0.1:3000/api/auth/otp/verify", {
    headers: { Origin: "http://127.0.0.1:3000", "X-Rada-Client": "web" },
    data: { email: "james.kamau@example.invalid", code: "123456" },
  });
  expect(response.status()).toBe(200);
}

test("the actual BFF returns a private attachment and preserves the upstream bytes", async ({
  request,
}) => {
  await signIn(request);
  const response = await request.get(
    "http://127.0.0.1:3000/api/rada/reports/trips.csv?to=2026-10-29&days=7",
    { headers: { "X-Rada-Tenant": tenant } },
  );
  expect(response.status()).toBe(200);
  expect(response.headers()["cache-control"]).toContain("no-store");
  expect(response.headers()["cache-control"]).toContain("private");
  expect(response.headers()["x-content-type-options"]).toBe("nosniff");
  expect(response.headers()["content-disposition"]).toBe(
    'attachment; filename="trips-2026-10-29-7d.csv"',
  );
  expect((await response.body()).toString("utf8")).toBe(exportFixture.csv);
});

test("the actual BFF rejects missing anchors, duplicate filters and unrecognized paths", async ({
  request,
}) => {
  await signIn(request);
  for (const query of [
    "days=7",
    "to=2026-10-29&days=32",
    "to=2026-10-29&days=1&days=2",
    "to=2026-10-29&tenant=injected",
  ]) {
    const response = await request.get(
      `http://127.0.0.1:3000/api/rada/reports/trips.csv?${query}`,
      { headers: { "X-Rada-Tenant": tenant } },
    );
    expect(response.status()).toBe(400);
    expect(response.headers()["content-disposition"]).toBeUndefined();
  }
  expect(
    (await request.get("http://127.0.0.1:3000/api/rada/reports/tripsXcsv?to=2026-10-29")).status(),
  ).toBe(404);
});

test("the actual BFF preserves API refusals and turns invalid or oversized files into JSON errors", async ({
  request,
}) => {
  await signIn(request);
  for (const [day, status, code] of [
    ["28", 403, "permission_denied"],
    ["27", 502, "unavailable"],
    ["26", 502, "response_too_large"],
  ] as const) {
    const response = await request.get(
      `http://127.0.0.1:3000/api/rada/reports/trips.csv?to=2026-10-${day}`,
      { headers: { "X-Rada-Tenant": tenant } },
    );
    expect(response.status()).toBe(status);
    expect(response.headers()["content-disposition"]).toBeUndefined();
    expect(await response.json()).toMatchObject({ error: { code } });
  }
  const wrongTenant = await request.get(
    "http://127.0.0.1:3000/api/rada/reports/trips.csv?to=2026-10-29",
    {
      headers: {
        "X-Rada-Tenant": fixtures.actors.office.tenant_id ?? "00000000-0000-4000-8000-000000000009",
      },
    },
  );
  expect(wrongTenant.status()).toBe(403);
});

test("cancelling the real BFF request closes its pending upstream stream", async ({ request }) => {
  await signIn(request);
  const cookies = (await request.storageState()).cookies
    .map((cookie) => `${cookie.name}=${cookie.value}`)
    .join("; ");
  const controller = new AbortController();
  const result = fetch("http://127.0.0.1:3000/api/rada/reports/trips.csv?to=2026-10-24", {
    signal: controller.signal,
    headers: { Cookie: cookies, "X-Rada-Tenant": tenant },
  }).catch((error: unknown) => error);
  const state = async (): Promise<unknown> => {
    const value: unknown = await (
      await request.get("http://127.0.0.1:18000/test/export-state")
    ).json();

    return value;
  };
  await expect.poll(state).toEqual({ pending: 1 });
  controller.abort();
  await result;
  await expect.poll(state).toEqual({ pending: 0 });
});
