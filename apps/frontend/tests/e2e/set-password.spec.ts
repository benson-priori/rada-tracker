import { randomBytes } from "node:crypto";

import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const office = "http://127.0.0.1:3001";
const checkPath = "**/api/auth/staff/password-link/check";
const redeemPath = "**/api/auth/staff/password-link/redeem";
const deadWording =
  "This link no longer works. It may have been used already, replaced by a newer link, or expired after 24 hours.";

const linkToken = () => `rada_pl_${randomBytes(32).toString("base64url")}`;

function watch(page: Page) {
  const urls: string[] = [];
  const errors: string[] = [];
  page.on("request", (request) => urls.push(request.url()));
  page.on("pageerror", (error) => errors.push(error.message));

  return { urls, errors };
}

async function stubCheck(page: Page) {
  await page.route(checkPath, (route) =>
    route.fulfill({
      json: {
        email: "frank@example.invalid",
        name: "Frank",
        expires_at: "2026-12-10T10:00:00Z",
      },
    }),
  );
}

test("a password link names the account, sets the password once and keeps the token out of every URL", async ({
  page,
}, info) => {
  const token = linkToken();
  const seen = watch(page);
  await stubCheck(page);
  const bodies: unknown[] = [];
  await page.route(redeemPath, async (route) => {
    bodies.push(route.request().postDataJSON());
    await route.fulfill({ json: { password_set: true } });
  });
  await page.goto(`${office}/set-password#${token}`);
  await expect(page).toHaveURL(`${office}/set-password`);
  await expect(page.getByLabel("Email")).toHaveValue("frank@example.invalid");
  await page.getByLabel("New password").fill("a long first passphrase 2026");
  await page.getByLabel("The same again").fill("a long first passphrase 2026");
  await page.getByRole("button", { name: "Set password", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Your password is set." })).toBeVisible();
  await expect(page.getByRole("button", { name: "Go to sign in", exact: true })).toBeVisible();
  expect(bodies).toEqual([{ token, password: "a long first passphrase 2026" }]);
  expect(seen.urls.filter((url) => url.includes(token))).toEqual([]);
  expect(
    (
      await new AxeBuilder({ page })
        .include("main")
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
  await page.screenshot({ path: info.outputPath("set-password-done.png"), fullPage: true });
  expect(seen.errors).toEqual([]);
});

test("a short or mismatched password is refused in the page and never sent", async ({ page }) => {
  const seen = watch(page);
  await stubCheck(page);
  let writes = 0;
  await page.route(redeemPath, async (route) => {
    writes += 1;
    await route.fulfill({ json: { password_set: true } });
  });
  await page.goto(`${office}/set-password#${linkToken()}`);
  await page.getByLabel("New password").fill("too short");
  await page.getByLabel("The same again").fill("too short");
  await page.getByRole("button", { name: "Set password", exact: true }).click();
  await expect(page.getByText("Choose a password of at least 12 characters.")).toBeVisible();
  await page.getByLabel("New password").fill("a long first passphrase 2026");
  await page.getByLabel("The same again").fill("a long first passphrase 2025");
  await page.getByRole("button", { name: "Set password", exact: true }).click();
  await expect(page.getByText("The two passwords differ.")).toBeVisible();
  expect(writes).toBe(0);
  expect(seen.errors).toEqual([]);
});

test("a dead link says so and offers no form", async ({ page }) => {
  const seen = watch(page);
  await page.route(checkPath, (route) =>
    route.fulfill({
      status: 404,
      json: { error: { code: "link_invalid", status: 404, request_id: "e2e-link-dead" } },
    }),
  );
  await page.goto(`${office}/set-password#${linkToken()}`);
  await expect(page.getByText(deadWording, { exact: false })).toBeVisible();
  await expect(page.getByLabel("New password")).toHaveCount(0);
  expect(seen.errors).toEqual([]);
});

test("a page opened without a link asks for the email's link and never posts", async ({ page }) => {
  const seen = watch(page);
  let posts = 0;
  await page.route("**/api/auth/staff/password-link/**", async (route) => {
    posts += 1;
    await route.abort();
  });
  await page.goto(`${office}/set-password#not-a-link`);
  await expect(
    page.getByText("Open the link from your email again.", { exact: false }),
  ).toBeVisible();
  expect(posts).toBe(0);
  expect(seen.errors).toEqual([]);
});
