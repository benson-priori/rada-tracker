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
const PHONE_ROUTES = /\/api\/rada\/(?:me\/phone(?:\/verify)?|auth\/step-up(?:\/send)?)$/;
const NEW_PHONE = "+254722000111";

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
    await expect(page.getByRole("region", { name: "Change your phone number" })).toHaveCount(0);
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
  const refresh = page.getByRole("button", { name: "Refresh sessions", exact: true });
  // The held route below must catch the refresh only: holding the page's first read would leave it waiting out the
  // client's deadline and its one repeat.
  await expect(refresh).toBeEnabled();
  let complete: (() => void) | undefined;
  const pending = new Promise<void>((resolve) => {
    complete = resolve;
  });
  await page.route("**/api/rada/sessions", async (route) => {
    await pending;
    await route.fulfill({ json: { items: [] } });
  });
  await refresh.click();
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
  await expect(
    page.getByText("You do not have permission to do that.", { exact: false }),
  ).toBeVisible();
  await expect(page.getByText("Reference:", { exact: false })).toHaveCount(0);
});

test("an owner changes their phone after a texted step-up, and only a valid code to the new number confirms it", async ({
  page,
}) => {
  const app = new Workspace(page);
  await app.open("/account");
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      json: {
        ...fixtures.actors.owner,
        permissions: [...fixtures.actors.owner.permissions, "phone_change"],
      },
    }),
  );
  let steppedUp = false;
  const writes: { path: string; body: unknown }[] = [];
  await page.route(PHONE_ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    writes.push({ path, body: request.postDataJSON() as unknown });
    if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else if (path === "/auth/step-up") {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-11-02T09:15:00Z" } });
    } else if (path === "/me/phone" && !steppedUp) {
      await route.fulfill({
        status: 403,
        json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
      });
    } else if (path === "/me/phone") {
      await route.fulfill({ status: 202, json: { status: "sent_if_available" } });
    } else if (writes.filter((row) => row.path === "/me/phone/verify").length === 1) {
      await route.fulfill({
        status: 400,
        json: { error: { code: "invalid_code", status: 400, request_id: "e2e-invalid-code" } },
      });
    } else {
      await route.fulfill({
        json: {
          user_id: fixtures.actors.owner.user_id,
          kind: "owner_user",
          kinds: ["owner_user"],
          name: "James Kamau",
          phone: NEW_PHONE,
          email: null,
          has_password: false,
          has_totp: false,
          cooling_until: "2026-11-03T09:20:00Z",
          created_at: "2026-10-01T08:00:00Z",
        },
      });
    }
  });
  await page.reload();

  const panel = page.getByRole("region", { name: "Change your phone number" });
  const phone = panel.getByLabel("New phone number");
  const send = panel.getByRole("button", { name: "Text a code to the new number", exact: true });
  await phone.fill("0722");
  await send.click();
  await expect(
    panel.getByText("Enter a Kenyan mobile number, like 0712 345 678.", { exact: true }),
  ).toBeVisible();
  expect(writes).toEqual([]);

  await phone.fill(" 0722 000 111 ");
  await send.click();
  await panel.getByLabel("Code from your email").fill("123456");
  await panel.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(
    panel.getByText("If 0722 000 111 can receive texts, we have sent it a six-digit code.", {
      exact: false,
    }),
  ).toBeVisible();
  expect(
    (
      await new AxeBuilder({ page })
        .include("main")
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);

  const code = panel.getByLabel("Code from the text");
  const confirm = panel.getByRole("button", { name: "Confirm new number", exact: true });
  await code.fill("12345");
  await confirm.click();
  await expect(
    panel.getByText("Enter the six digits from the text.", { exact: true }),
  ).toBeVisible();
  await code.fill("654321");
  await confirm.click();
  await expect(
    panel.getByText("That code is not right or has expired.", { exact: false }),
  ).toBeVisible();
  await code.fill("111222");
  await confirm.click();
  await expect(
    panel.getByText(`Your phone number is now ${NEW_PHONE}.`, { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(NEW_PHONE, { exact: true })).toBeVisible();

  const begin = { path: "/me/phone", body: { phone: "0722 000 111" } };
  expect(writes).toEqual([
    begin,
    { path: "/auth/step-up/send", body: {} },
    { path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    begin,
    { path: "/me/phone/verify", body: { code: "654321" } },
    { path: "/me/phone/verify", body: { code: "111222" } },
  ]);

  await page.getByRole("button", { name: "Reload profile", exact: true }).click();
  await expect(page.getByText("+254712345678", { exact: true })).toBeVisible();
  expect(app.errors).toEqual([]);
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
        data: { email: "james.kamau@example.invalid", code: "123456" },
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
