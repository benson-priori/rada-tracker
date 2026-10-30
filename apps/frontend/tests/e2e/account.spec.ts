import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const other = fixtures.data.sessions.find((row) => !row.current);
if (!other) {
  throw new Error("Missing synthetic other-device session");
}
const sessionPath = `**/api/rada/sessions/${other.session_id}`;
const revokeLabel = `Sign out ${other.user_agent}`;

for (const kind of ["owner", "office"] as const) {
  test(`${kind} account is available without business permissions and escapes device labels`, async ({
    page,
  }, info) => {
    const app = new Workspace(page, kind);
    await app.open("/account");
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ json: { ...fixtures.actors[kind], permissions: [] } }),
    );
    await page.route("**/api/rada/sessions", (route) =>
      route.fulfill({
        json: {
          items: fixtures.data.sessions.map((row) =>
            row.current ? row : { ...row, device_name: "<script>unexpected()</script>" },
          ),
        },
      }),
    );
    await page.reload();
    await expect(
      page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Account" }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Your account. Your control." })).toBeVisible();
    await expect(page.getByText("This session", { exact: true })).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Sign out <script>unexpected()</script>", exact: true }),
    ).toBeVisible();
    if (kind === "office") {
      await expect(page.getByText("office@example.invalid", { exact: true })).toBeVisible();
    }
    expect(
      (
        await new AxeBuilder({ page })
          .include("main")
          .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
          .analyze()
      ).violations,
    ).toEqual([]);
    await page.screenshot({ path: info.outputPath(`${kind}-account.png`), fullPage: true });
    expect(app.errors).toEqual([]);
  });
}

test("session revocation names the consequence, cancels cleanly and submits once", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/account");
  let writes = 0;
  let complete: (() => void) | undefined;
  const pending = new Promise<void>((resolve) => {
    complete = resolve;
  });
  await page.route(sessionPath, async (route) => {
    writes += 1;
    expect(route.request().method()).toBe("DELETE");
    await pending;
    await route.fulfill({ status: 204 });
  });
  await page.getByRole("button", { name: revokeLabel, exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(other.user_agent ?? "");
  await expect(dialog).toContainText("will lose access");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(writes).toBe(0);
  await page.getByRole("button", { name: revokeLabel, exact: true }).click();
  await dialog.getByRole("button", { name: "Sign out this device", exact: true }).click();
  await expect(dialog.getByRole("button", { name: "Signing out…" })).toBeDisabled();
  await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeDisabled();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  complete?.();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("The device was signed out.", { exact: false })).toBeVisible();
  expect(writes).toBe(1);
});

test("an uncertain revoke cannot repeat until a successful authoritative reload", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/account");
  let writes = 0;
  await page.route(sessionPath, async (route) => {
    writes += 1;
    await route.abort("failed");
  });
  await page.getByRole("button", { name: revokeLabel, exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Sign out this device", exact: true })
    .click();
  await expect(page.getByText("The request was not confirmed.", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: revokeLabel, exact: true })).toBeDisabled();
  await page.route("**/api/rada/sessions", (route) =>
    route.fulfill({
      status: 503,
      json: { error: { code: "unavailable", status: 503, request_id: "session-read-failed" } },
    }),
  );
  await page.getByRole("button", { name: "Refresh sessions", exact: true }).click();
  await expect(page.getByText("Reference: session-read-failed", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: revokeLabel, exact: true })).toHaveCount(0);
  await page.route("**/api/rada/sessions", (route) =>
    route.fulfill({ json: { items: fixtures.data.sessions } }),
  );
  await page.getByRole("button", { name: "Refresh sessions", exact: true }).click();
  await expect(page.getByRole("button", { name: revokeLabel, exact: true })).toBeEnabled();
  expect(writes).toBe(1);
});

test("account reads distinguish loading, errors and a returned empty list", async ({ page }) => {
  const app = new Workspace(page);
  await app.open("/account");
  let complete: (() => void) | undefined;
  const pending = new Promise<void>((resolve) => {
    complete = resolve;
  });
  await page.route("**/api/rada/sessions", async (route) => {
    await pending;
    await route.fulfill({ json: { items: [] } });
  });
  await page.getByRole("button", { name: "Refresh sessions", exact: true }).click();
  await expect(page.getByRole("status", { name: "Loading sessions" })).toBeVisible();
  await expect(page.getByText("No sessions returned", { exact: true })).toHaveCount(0);
  complete?.();
  await expect(page.getByText("No sessions returned", { exact: true })).toBeVisible();
  await page.route("**/api/rada/me/profile", (route) =>
    route.fulfill({
      status: 403,
      json: { error: { code: "permission_denied", status: 403, request_id: "profile-refused" } },
    }),
  );
  await page.getByRole("button", { name: "Reload profile" }).click();
  await expect(page.getByText("Reference: profile-refused", { exact: true })).toBeVisible();
});

test("actual BFF protects session reads and revocation with cookies, origin and strict bodies", async ({
  request,
}) => {
  const path = `http://127.0.0.1:3000/api/rada/sessions/${other.session_id}`;
  expect((await request.get("http://127.0.0.1:3000/api/rada/sessions")).status()).toBe(401);
  expect(
    (
      await request.post("http://127.0.0.1:3000/api/auth/otp/verify", {
        headers: { Origin: "http://127.0.0.1:3000", "X-Rada-Client": "web" },
        data: { phone: "+254712345678", code: "123456" },
      })
    ).status(),
  ).toBe(200);
  const list = await request.get("http://127.0.0.1:3000/api/rada/sessions");
  expect(list.status()).toBe(200);
  expect(list.headers()["cache-control"]).toBe("private, no-store");
  expect(
    (
      await request.delete(path, {
        headers: { Origin: "https://attacker.invalid", "X-Rada-Client": "web" },
        data: {},
      })
    ).status(),
  ).toBe(403);
  const headers = { Origin: "http://127.0.0.1:3000", "X-Rada-Client": "web" };
  expect(
    (
      await request.delete(path, { headers, data: { user_id: fixtures.actors.office.user_id } })
    ).status(),
  ).toBe(400);
  expect((await request.delete(path, { headers, data: {} })).status()).toBe(204);
  expect(
    (
      await request.delete(
        "http://127.0.0.1:3000/api/rada/sessions/00000000-0000-4000-8000-000000009999",
        { headers, data: {} },
      )
    ).status(),
  ).toBe(404);
});
