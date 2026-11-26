import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ROUTES =
  /\/api\/(?:auth\/me|rada\/(?:staff\/technician-phones\/(?!auto-approvals)[^?]+|auth\/step-up(?:\/send)?))(?:\?.*)?$/;
const SWITCH_ROUTES =
  /\/api\/rada\/(?:staff\/technician-phones\/(?:auto-approvals|[^/?]+\/auto-approve)|auth\/step-up(?:\/send)?)(?:\?.*)?$/;
const TECH = "7d1c5a2e-0000-4000-8000-000000000101";
const PHONE = "7d1c5a2e-0000-4000-8000-000000000102";
const WAITING = {
  device_id: PHONE,
  user_id: TECH,
  name: "Rada on Android",
  platform: "android",
  created_at: "2026-11-22T07:30:00Z",
  technician_name: "Otieno Fundi",
  technician_phone: "+254711000222",
  technician_status: "active",
};

const office = (permissions: readonly string[]) => ({
  ...fixtures.actors.office,
  permissions,
});

test("office staff approve a technician's replacement phone after a step-up, told what it does", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  await app.open("/technicians");
  let waiting = [WAITING];
  let steppedUp = false;
  const writes: { path: string; body: unknown }[] = [];
  await page.route(ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (path === "/api/auth/me") {
      await route.fulfill({ json: fixtures.actors.office });
    } else if (request.method() === "GET") {
      await route.fulfill({ json: { items: waiting, total: waiting.length } });
    } else {
      writes.push({ path, body: request.postDataJSON() });
      if (path === "/auth/step-up/send") {
        await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
      } else if (path === "/auth/step-up") {
        steppedUp = true;
        await route.fulfill({ json: { until: "2026-11-22T09:05:00Z" } });
      } else if (!steppedUp) {
        await route.fulfill({
          status: 403,
          json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
        });
      } else {
        waiting = [];
        await route.fulfill({
          json: {
            changed: true,
            sms: "provider_unavailable",
            phone: {
              device_id: PHONE,
              user_id: TECH,
              name: "Rada on Android",
              platform: "android",
              status: "active",
              created_at: WAITING.created_at,
              approved_at: "2026-11-22T09:00:00Z",
            },
          },
        });
      }
    }
  });
  await page.reload();

  const panel = page.getByRole("region", { name: "Phones waiting for approval" });
  await expect(panel).toContainText("Otieno Fundi");
  await expect(panel).toContainText("+254711000222");
  await expect(panel).toContainText("Rada on Android · Android");
  await panel.getByRole("button", { name: "Approve the new phone of Otieno Fundi" }).click();
  const dialog = page.getByRole("dialog", { name: "Approve this phone?" });
  await expect(dialog).toContainText("Call Otieno Fundi on +254711000222");
  await expect(dialog).toContainText("current phone is signed out and locked for good");
  await dialog.getByRole("button", { name: "Approve phone", exact: true }).click();
  await page.getByLabel("Code from your email").fill("123456");
  await page.getByRole("button", { name: "Verify and continue", exact: true }).click();

  await expect(panel).toContainText(
    "Otieno Fundi's new phone is approved, but we couldn't confirm the text reached them. Call them",
  );
  await expect(panel).toContainText("No phone is waiting for approval.");
  await expect(dialog).toHaveCount(0);
  expect(writes).toEqual([
    { path: `/staff/technician-phones/${PHONE}/approve`, body: { user_id: TECH } },
    { path: "/auth/step-up/send", body: {} },
    { path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { path: `/staff/technician-phones/${PHONE}/approve`, body: { user_id: TECH } },
  ]);
  expect(app.errors).toEqual([]);
});

test("office staff who may only view technicians see the waiting phone but cannot approve it", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  await app.open("/technicians");
  await page.route(ROUTES, (route) =>
    new URL(route.request().url()).pathname === "/api/auth/me"
      ? route.fulfill({ json: office(["overview", "customers_view", "technicians_view"]) })
      : route.fulfill({ json: { items: [WAITING], total: 1 } }),
  );
  await page.reload();

  const panel = page.getByRole("region", { name: "Phones waiting for approval" });
  await expect(panel).toContainText("Otieno Fundi");
  await expect(panel.getByRole("button", { name: /Approve/ })).toHaveCount(0);
  await expect(
    page.getByRole("region", { name: "Phones approved automatically" }).getByRole("button"),
  ).toHaveCount(0);
});

test("the office is told a phone is waiting on every page, and declining it clears the count", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  await app.open("/dashboard");
  let waiting = [WAITING];
  let steppedUp = false;
  const writes: { path: string; body: unknown }[] = [];
  await page.route(ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (path === "/api/auth/me") {
      await route.fulfill({ json: fixtures.actors.office });
    } else if (path === "/staff/technician-phones/pending/count") {
      await route.fulfill({ json: { total: waiting.length } });
    } else if (request.method() === "GET") {
      await route.fulfill({ json: { items: waiting, total: waiting.length } });
    } else {
      writes.push({ path, body: request.postDataJSON() });
      if (path === "/auth/step-up/send") {
        await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
      } else if (path === "/auth/step-up") {
        steppedUp = true;
        await route.fulfill({ json: { until: "2026-11-22T09:05:00Z" } });
      } else if (!steppedUp) {
        await route.fulfill({
          status: 403,
          json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
        });
      } else {
        waiting = [];
        await route.fulfill({
          json: {
            changed: true,
            phone: {
              device_id: PHONE,
              user_id: TECH,
              name: "Rada on Android",
              platform: "android",
              status: "locked",
              created_at: WAITING.created_at,
              approved_at: null,
            },
          },
        });
      }
    }
  });
  await page.reload();

  const menu = page.getByRole("navigation", { name: "Main" });
  await expect(menu.getByLabel("1 waiting")).toBeVisible();
  const alert = page.locator(".portal-alert");
  await expect(alert).toContainText("1 technician phone is waiting for approval.");
  await alert.getByRole("link", { name: "Review it" }).click();

  const panel = page.getByRole("region", { name: "Phones waiting for approval" });
  await expect(panel).toContainText("Otieno Fundi");
  await expect(alert).toHaveCount(0);
  await panel.getByRole("button", { name: "Decline the new phone of Otieno Fundi" }).click();
  const dialog = page.getByRole("dialog", { name: "Decline this phone?" });
  await expect(dialog).toContainText("will never be able to sign in to Otieno Fundi's account");
  await expect(dialog).toContainText("Their current phone keeps working and nobody is texted");
  await dialog.getByRole("button", { name: "Decline phone", exact: true }).click();
  await page.getByLabel("Code from your email").fill("123456");
  await page.getByRole("button", { name: "Verify and continue", exact: true }).click();

  await expect(panel).toContainText(
    "Rada on Android is declined and can never sign in to Otieno Fundi's account.",
  );
  await expect(panel).toContainText("No phone is waiting for approval.");
  await expect(menu.getByLabel("1 waiting")).toHaveCount(0);
  expect(writes).toEqual([
    { path: `/staff/technician-phones/${PHONE}/decline`, body: { user_id: TECH } },
    { path: "/auth/step-up/send", body: {} },
    { path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { path: `/staff/technician-phones/${PHONE}/decline`, body: { user_id: TECH } },
  ]);
  expect(app.errors).toEqual([]);
});

test("a disabled technician's waiting phone can only be declined", async ({ page }) => {
  const app = new Workspace(page, "office");
  await app.open("/technicians");
  const disabled = { ...WAITING, technician_status: "disabled" };
  await page.route(ROUTES, (route) =>
    new URL(route.request().url()).pathname === "/api/auth/me"
      ? route.fulfill({ json: fixtures.actors.office })
      : route.fulfill({ json: { items: [disabled], total: 1 } }),
  );
  await page.reload();

  const panel = page.getByRole("region", { name: "Phones waiting for approval" });
  await expect(panel).toContainText("Enable their account to approve it.");
  await expect(panel.getByRole("button", { name: /Approve/ })).toHaveCount(0);
  await expect(
    panel.getByRole("button", { name: "Decline the new phone of Otieno Fundi" }),
  ).toBeVisible();
});

test("office staff approve a technician's new phones automatically until a day ends, then stop, after a step-up", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  await app.open("/technicians");
  const tech = fixtures.data.technicianUsers[0];
  const switchPath = `/staff/technician-phones/${tech.id}/auto-approve`;
  const until = "2030-06-30T23:59:59+03:00";
  let switched: object[] = [];
  let steppedUp = false;
  const writes: { method: string; path: string; body: unknown }[] = [];
  await page.route(SWITCH_ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (request.method() === "GET") {
      await route.fulfill({ json: { items: switched } });

      return;
    }
    writes.push({ method: request.method(), path, body: request.postDataJSON() });
    if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else if (path === "/auth/step-up") {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-11-25T09:05:00Z" } });
    } else if (!steppedUp) {
      await route.fulfill({
        status: 403,
        json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
      });
    } else if (request.method() === "PUT") {
      const set = { user_id: tech.id, until, set_at: "2026-11-25T09:00:00Z" };
      switched = [{ ...set, name: tech.name, phone: tech.phone }];
      await route.fulfill({ json: set });
    } else {
      switched = [];
      await route.fulfill({ status: 204 });
    }
  });
  await page.reload();

  const panel = page.getByRole("region", { name: "Phones approved automatically" });
  await expect(panel).toContainText("No technician's phones are approved automatically.");
  await panel.getByRole("button", { name: "Turn on", exact: true }).click();
  const on = page.getByRole("dialog", { name: "Approve a technician's new phones automatically?" });
  await expect(on).toContainText("Use it only for an account you control");
  await expect(on.getByRole("button", { name: "Turn on", exact: true })).toBeDisabled();
  await on.getByRole("combobox", { name: /^Technician/ }).selectOption(tech.id);
  await on.getByLabel("Approve new phones until the end of").fill("2030-06-30");
  await on.getByRole("button", { name: "Turn on", exact: true }).click();
  await page.getByLabel("Code from your email").fill("123456");
  await page.getByRole("button", { name: "Verify and continue", exact: true }).click();

  await expect(panel).toContainText(`a new phone ${tech.name} registers works at once.`);
  await expect(on).toHaveCount(0);
  await panel.getByRole("button", { name: `Turn off automatic approval for ${tech.name}` }).click();
  const off = page.getByRole("dialog", { name: "Turn off automatic approval?" });
  await expect(off).toContainText("Phones already approved keep working.");
  await off.getByRole("button", { name: "Turn off", exact: true }).click();

  await expect(panel).toContainText(`${tech.name}'s new phones wait for your approval again.`);
  await expect(panel).toContainText("No technician's phones are approved automatically.");
  expect(writes).toEqual([
    { method: "PUT", path: switchPath, body: { until } },
    { method: "POST", path: "/auth/step-up/send", body: {} },
    { method: "POST", path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { method: "PUT", path: switchPath, body: { until } },
    { method: "DELETE", path: switchPath, body: null },
  ]);
  expect(app.errors).toEqual([]);
});
