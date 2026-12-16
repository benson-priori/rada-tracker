import { randomBytes, randomUUID } from "node:crypto";

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { Workspace } from "./workspace";

const acceptPath = "**/api/rada/invites/accept";
const spentWording =
  "This invitation can't be used. It may have expired, been used already, or been sent to another number. Ask the fleet owner to send a new one.";

const inviteToken = () => randomBytes(16).toString("base64url");

function requestedUrls(page: Page) {
  const urls: string[] = [];
  page.on("request", (request) => urls.push(request.url()));

  return urls;
}

test("an invitation link is accepted once, with the token only in the body, and shows the role", async ({
  page,
}, info) => {
  const token = inviteToken();
  const tenantId = randomUUID();
  const urls = requestedUrls(page);
  const app = new Workspace(page);
  await app.open(`/invite#${token}`);
  await expect(page).toHaveURL("http://127.0.0.1:3000/invite");
  await expect(page.getByRole("heading", { name: "Join a fleet" })).toBeVisible();
  const bodies: unknown[] = [];
  let complete: (() => void) | undefined;
  const pending = new Promise<void>((resolve) => {
    complete = resolve;
  });
  await page.route(acceptPath, async (route) => {
    expect(route.request().method()).toBe("POST");
    bodies.push(route.request().postDataJSON());
    await pending;
    await route.fulfill({ json: { role: "manager", tenant_id: tenantId, vehicle_scope: null } });
  });
  await page.getByRole("button", { name: "Accept invitation", exact: true }).click();
  await expect(page.getByRole("button", { name: "Accepting…", exact: true })).toBeDisabled();
  complete?.();
  await expect(page.getByRole("heading", { name: "You have joined the fleet" })).toBeVisible();
  await expect(page.getByText("manager", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open the fleet", exact: true })).toHaveAttribute(
    "href",
    `/dashboard?tenant=${tenantId}`,
  );
  expect(bodies).toEqual([{ token }]);
  expect(urls.filter((url) => url.includes(token))).toEqual([]);
  expect(
    (
      await new AxeBuilder({ page })
        .include("main")
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
  await page.screenshot({ path: info.outputPath("invite-joined.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});

test("a spent invitation shows the wording and no reference, and cannot be sent again", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open(`/invite#${inviteToken()}`);
  let writes = 0;
  await page.route(acceptPath, async (route) => {
    writes += 1;
    await route.fulfill({
      status: 404,
      json: { error: { code: "invite_not_found", status: 404, request_id: "e2e-invite-spent" } },
    });
  });
  const accept = page.getByRole("button", { name: "Accept invitation", exact: true });
  await accept.click();
  await expect(page.getByText(spentWording, { exact: false })).toBeVisible();
  await expect(page.getByText("Reference:", { exact: false })).toHaveCount(0);
  await expect(accept).toBeDisabled();
  expect(writes).toBe(1);
  expect(app.errors).toEqual([]);
});

test("an uncertain accept can be tried again with the same token", async ({ page }) => {
  const token = inviteToken();
  const app = new Workspace(page);
  await app.open(`/invite#${token}`);
  const bodies: unknown[] = [];
  await page.route(acceptPath, async (route) => {
    bodies.push(route.request().postDataJSON());
    if (bodies.length === 1) {
      await route.abort("failed");

      return;
    }
    await route.fulfill({ json: { role: "viewer", tenant_id: randomUUID(), vehicle_scope: [] } });
  });
  const accept = page.getByRole("button", { name: "Accept invitation", exact: true });
  await accept.click();
  await expect(
    page.getByText(
      "Rada could not be reached. Check your internet connection, then reload to see whether this went through before trying again.",
      {
        exact: true,
      },
    ),
  ).toBeVisible();
  await expect(accept).toBeEnabled();
  await accept.click();
  await expect(page.getByRole("heading", { name: "You have joined the fleet" })).toBeVisible();
  expect(bodies).toEqual([{ token }, { token }]);
});

test("a retry after a lost reply that finds the invitation used offers the overview", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open(`/invite#${inviteToken()}`);
  let writes = 0;
  await page.route(acceptPath, async (route) => {
    writes += 1;
    if (writes === 1) {
      await route.abort("failed");

      return;
    }
    await route.fulfill({
      status: 404,
      json: { error: { code: "invite_not_found", status: 404, request_id: "e2e-invite-used" } },
    });
  });
  const accept = page.getByRole("button", { name: "Accept invitation", exact: true });
  await expect(page.getByRole("link", { name: "Open overview" })).toHaveCount(0);
  await accept.click();
  await expect(accept).toBeEnabled();
  await expect(page.getByRole("link", { name: "Open overview" })).toHaveCount(0);
  await accept.click();
  await expect(page.getByText(spentWording, { exact: false })).toBeVisible();
  await expect(page.getByRole("link", { name: "Open overview", exact: true })).toHaveAttribute(
    "href",
    "/dashboard",
  );
  await expect(accept).toBeDisabled();
  await page.setViewportSize({ width: 360, height: 740 });
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(360);
  expect(writes).toBe(2);
  expect(app.errors).toEqual([]);
});

for (const [name, hash] of [
  ["no fragment", ""],
  ["a short token", `#${inviteToken().slice(1)}`],
  ["a token with a slash", `#${inviteToken().slice(1)}/`],
] as const) {
  test(`a link with ${name} shows no invitation and never posts`, async ({ page }) => {
    const urls = requestedUrls(page);
    const app = new Workspace(page);
    await app.open(`/invite${hash}`);
    await expect(page).toHaveURL("http://127.0.0.1:3000/invite");
    await expect(page.getByText("No invitation to accept", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Accept invitation" })).toHaveCount(0);
    expect(urls.filter((url) => url.includes("/invites/accept"))).toEqual([]);
    expect(app.errors).toEqual([]);
  });
}
