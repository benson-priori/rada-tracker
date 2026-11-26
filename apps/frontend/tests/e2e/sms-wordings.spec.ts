import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ROUTES =
  /\/api\/(?:auth\/me|rada\/(?:staff\/sms-wordings(?:\/[a-z0-9_.]+(?:\/history|\/revert)?)?|auth\/step-up(?:\/send)?))(?:\?.*)?$/;
const PEER = "00000000-0000-4000-8000-000000000601";
const SEED = "Rada: tracking is live on {plate}. Open the Rada app to see it on the map.";
const MARKUP =
  "Rada: tracking is live on {plate} <b>now</b>. Open the Rada app to see it on the map.";
const RACED = "Rada: {plate} is now tracked live. Open the Rada app to see it on the map.";
const FIXED = "Rada: {plate} is live now. Open the Rada app to see it on the map.";
const CODE = "Rada code: {code}. It expires in 5 minutes. Never share it with anyone.";

interface Version {
  version: number;
  text: string;
  updated_at: string;
  updated_by: string | null;
}

test("office staff change an SMS wording over its version and return it to the seed, after a step-up", async ({
  page,
}, info) => {
  const app = new Workspace(page, "office");
  await app.open("/sms-wordings");
  const actor = {
    ...fixtures.actors.office,
    permissions: [...fixtures.actors.office.permissions, "platform_settings"],
  };
  const versions: Version[] = [
    { version: 2, text: MARKUP, updated_at: "2026-10-30T09:00:00Z", updated_by: PEER },
    { version: 1, text: SEED, updated_at: "2026-10-01T08:00:00Z", updated_by: null },
  ];
  const live = () => ({
    key: "install.vehicle_live",
    guarded: false,
    placeholders: ["plate"],
    seed: SEED,
    ...versions[0],
  });
  const add = (text: string, by: string) =>
    versions.unshift({
      version: (versions[0]?.version ?? 0) + 1,
      text,
      updated_at: "2026-11-02T09:00:00Z",
      updated_by: by,
    });
  const guarded = {
    key: "identity.sign_in_code",
    text: CODE,
    version: 1,
    guarded: true,
    placeholders: ["code"],
    seed: CODE,
    updated_at: "2026-10-01T08:00:00Z",
    updated_by: null,
  };
  const refuse = (status: number, code: string, fields?: { path: string; type: string }[]) => ({
    status,
    json: { error: { code, status, request_id: `e2e-${code}`, ...(fields ? { fields } : {}) } },
  });
  let steppedUp = false;
  let raced = false;
  const writes: { method: string; path: string; body: unknown }[] = [];
  await page.route(ROUTES, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (path === "/api/auth/me") {
      await route.fulfill({ json: actor });

      return;
    }
    if (request.method() === "GET") {
      if (path === "/staff/sms-wordings") {
        await route.fulfill({ json: { items: [live(), guarded] } });
      } else if (path === "/staff/sms-wordings/install.vehicle_live/history") {
        await route.fulfill({ json: { items: versions, next_before: null } });
      } else if (path === "/staff/sms-wordings/identity.sign_in_code/history") {
        await route.fulfill({
          json: {
            items: [{ version: 1, text: CODE, updated_at: guarded.updated_at, updated_by: null }],
            next_before: null,
          },
        });
      } else {
        await route.fallback();
      }

      return;
    }
    const body = request.postDataJSON() as { text?: string; version: number };
    writes.push({ method: request.method(), path, body });
    if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else if (path === "/auth/step-up") {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-11-02T09:05:00Z" } });
    } else if (path === "/staff/sms-wordings/identity.sign_in_code") {
      await route.fulfill(refuse(403, "guarded_writes_off"));
    } else if (body.text?.includes("0712")) {
      await route.fulfill(refuse(400, "invalid", [{ path: "body.text", type: "phone_shaped" }]));
    } else if (!steppedUp) {
      await route.fulfill(refuse(403, "step_up_required"));
    } else if (!raced) {
      raced = true;
      add(RACED, PEER);
      await route.fulfill(refuse(409, "stale_version"));
    } else if (body.version !== versions[0]?.version) {
      await route.fulfill(refuse(409, "stale_version"));
    } else {
      add(path.endsWith("/revert") ? SEED : (body.text ?? ""), actor.user_id);
      await route.fulfill({ json: live() });
    }
  });
  await page.reload();

  await expect(
    page.getByRole("heading", { name: "The words of every text Rada sends." }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Open install.vehicle_live", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "SMS wording install.vehicle_live" });
  await expect(dialog.getByText("In force: version 2", { exact: false })).toBeVisible();
  await expect(dialog.getByText("<b>now</b>", { exact: false }).first()).toBeVisible();
  await expect(dialog.locator("b")).toHaveCount(0);

  await dialog.getByRole("button", { name: "Change wording", exact: true }).click();
  const box = dialog.getByLabel("New wording", { exact: true });
  await box.fill(`${SEED} Call 0712345678.`);
  await dialog.getByRole("button", { name: "Save wording", exact: true }).click();
  await expect(dialog.getByText("Remove the phone number.", { exact: false })).toBeVisible();
  await expect(box).toHaveAttribute("aria-invalid", "true");

  await box.fill(FIXED);
  await expect(box).toHaveAttribute("aria-invalid", "false");
  await dialog.getByRole("button", { name: "Save wording", exact: true }).click();
  await dialog.getByLabel("Code from your email").fill("123456");
  await dialog.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(
    dialog.getByText("Someone changed this wording since you opened it.", { exact: false }),
  ).toBeVisible();
  await expect(dialog.getByText("In force: version 3", { exact: false })).toBeVisible();
  await expect(box).toHaveValue(FIXED);
  await dialog.getByRole("button", { name: "Save wording", exact: true }).click();
  await expect(dialog.getByText("In force: version 4", { exact: false })).toBeVisible();
  await expect(dialog.getByRole("listitem").filter({ hasText: "Version 4" })).toContainText(FIXED);

  await dialog.getByRole("button", { name: "Return to the approved seed", exact: true }).click();
  await dialog.getByRole("button", { name: "Confirm return to the seed", exact: true }).click();
  await expect(dialog.getByText("In force: version 5", { exact: false })).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "The approved seed is in force", exact: true }),
  ).toBeDisabled();
  await dialog.getByRole("button", { name: "Close dialog" }).click();

  await page.getByRole("button", { name: "Open identity.sign_in_code", exact: true }).click();
  const signIn = page.getByRole("dialog", { name: "SMS wording identity.sign_in_code" });
  await expect(signIn.getByText("Guarded wording:", { exact: false })).toBeVisible();
  await signIn.getByRole("button", { name: "Change wording", exact: true }).click();
  await signIn
    .getByLabel("New wording", { exact: true })
    .fill("Rada sign-in code: {code}. It expires in 5 minutes. Never share it with anyone.");
  await signIn.getByRole("button", { name: "Save wording", exact: true }).click();
  await expect(
    signIn.getByText("changes to guarded wordings are switched off for now", { exact: false }),
  ).toBeVisible();

  const key = "/staff/sms-wordings/install.vehicle_live";
  expect(writes).toEqual([
    { method: "PUT", path: key, body: { text: `${SEED} Call 0712345678.`, version: 2 } },
    { method: "PUT", path: key, body: { text: FIXED, version: 2 } },
    { method: "POST", path: "/auth/step-up/send", body: {} },
    { method: "POST", path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { method: "PUT", path: key, body: { text: FIXED, version: 2 } },
    { method: "PUT", path: key, body: { text: FIXED, version: 3 } },
    { method: "POST", path: `${key}/revert`, body: { version: 4 } },
    {
      method: "PUT",
      path: "/staff/sms-wordings/identity.sign_in_code",
      body: {
        text: "Rada sign-in code: {code}. It expires in 5 minutes. Never share it with anyone.",
        version: 1,
      },
    },
  ]);
  await page.screenshot({ path: info.outputPath("sms-wordings.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});
