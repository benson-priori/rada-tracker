import { expect, test } from "@playwright/test";

import fixtures from "../../packages/demo-data/src/fixtures.json";
import { Workspace } from "./workspace";

const ACTIONS =
  /\/api\/rada\/(?:staff\/devices(?:\/\d{15}(?:\/commissioned|\/quarantine\/clear)?)?|auth\/step-up(?:\/send)?)$/;

function first<T>(items: readonly T[]): T {
  const item = items[0];
  if (!item) {
    throw new Error("Missing test fixture");
  }

  return item;
}

test("office staff stock a tracker, mark it commissioned and clear quarantine after a step-up and a SIM change", async ({
  page,
}, info) => {
  const app = new Workspace(page, "office");
  await app.open("/devices");
  const added = {
    ...first(fixtures.data.devices),
    imei: "356307042441013",
    model: "FMB140",
    status: "stock",
    tenant_id: null,
    plate: null,
    online: false,
    quarantined: true,
    commissioned_at: null,
    sim_iccid: "89254021234567890123",
    attested_iccid: "89254029876543210987",
  };
  const reported = "89254025555555555555";
  let current = added;
  let steppedUp = false;
  let simChanged = false;
  const writes: { path: string; body: unknown }[] = [];
  await page.route(ACTIONS, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/rada/, "");
    if (request.method() === "GET") {
      if (path === `/staff/devices/${current.imei}`) {
        await route.fulfill({ json: current });
      } else {
        await route.fallback();
      }

      return;
    }
    const body: unknown = request.postDataJSON();
    writes.push({ path, body });
    if (path === "/staff/devices") {
      await route.fulfill({ status: 201, json: current });
    } else if (path.endsWith("/commissioned")) {
      current = { ...current, commissioned_at: "2026-10-30T09:00:00Z" };
      await route.fulfill({ status: 204 });
    } else if (path.endsWith("/quarantine/clear") && !steppedUp) {
      await route.fulfill({
        status: 403,
        json: { error: { code: "step_up_required", status: 403, request_id: "e2e-step-up" } },
      });
    } else if (path.endsWith("/quarantine/clear") && !simChanged) {
      simChanged = true;
      current = { ...current, attested_iccid: reported };
      await route.fulfill({
        status: 409,
        json: { error: { code: "attestation_changed", status: 409, request_id: "e2e-sim" } },
      });
    } else if (path.endsWith("/quarantine/clear")) {
      current = { ...current, quarantined: false, sim_iccid: current.attested_iccid };
      await route.fulfill({ status: 204 });
    } else if (path === "/auth/step-up/send") {
      await route.fulfill({ status: 202, json: { status: "sent_if_registered" } });
    } else {
      steppedUp = true;
      await route.fulfill({ json: { until: "2026-10-30T09:05:00Z" } });
    }
  });

  await page.getByRole("button", { name: "Add tracker", exact: true }).click();
  const form = page.getByRole("dialog", { name: "Add a tracker to stock" });
  await form.getByLabel("IMEI").fill(added.imei);
  await form.getByLabel("Model").fill("FMB140");
  await form.getByLabel("SIM ICCID (optional)").fill(added.sim_iccid);
  await form.getByRole("button", { name: "Add to stock", exact: true }).click();

  const details = page.getByRole("dialog", { name: `Tracker ${added.imei}` });
  await expect(details.getByRole("heading", { name: "Inventory actions" })).toBeVisible();
  await details.getByRole("button", { name: "Mark commissioned", exact: true }).click();
  await expect(details.getByText(/passed its commissioning checks, dated now/)).toBeVisible();
  await details.getByRole("button", { name: "Confirm commissioned", exact: true }).click();
  await expect(
    details.getByRole("button", { name: "Mark commissioned", exact: true }),
  ).toBeVisible();

  await details.getByRole("button", { name: "Clear quarantine", exact: true }).click();
  await details.getByLabel(/Use the SIM the tracker reported/).check();
  await expect(
    details.getByText(`The inventory SIM becomes ${added.attested_iccid}.`, { exact: false }),
  ).toBeVisible();
  await details.getByRole("button", { name: "Confirm clear quarantine", exact: true }).click();
  await details.getByLabel("Code from your email").fill("123456");
  await details.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(details.getByText(/reported another SIM while you were deciding/)).toBeVisible();
  const newSim = details.getByLabel(`Use the SIM the tracker reported (${reported})`);
  await expect(newSim).not.toBeChecked();
  await newSim.check();
  await expect(
    details.getByText(`The inventory SIM becomes ${reported}.`, { exact: false }),
  ).toBeVisible();
  await details.getByRole("button", { name: "Confirm clear quarantine", exact: true }).click();
  await expect(details.getByText("Not quarantined", { exact: true })).toBeVisible();
  await expect(details.getByRole("button", { name: "Clear quarantine", exact: true })).toBeHidden();

  const clear = `/staff/devices/${added.imei}/quarantine/clear`;
  expect(writes).toEqual([
    {
      path: "/staff/devices",
      body: { imei: added.imei, model: "FMB140", sim_iccid: added.sim_iccid, plate: null },
    },
    { path: `/staff/devices/${added.imei}/commissioned`, body: {} },
    { path: clear, body: { accept_iccid: true, expected_iccid: added.attested_iccid } },
    { path: "/auth/step-up/send", body: {} },
    { path: "/auth/step-up", body: { method: "email_code", code: "123456" } },
    { path: clear, body: { accept_iccid: true, expected_iccid: added.attested_iccid } },
    { path: clear, body: { accept_iccid: true, expected_iccid: reported } },
  ]);
  await page.screenshot({ path: info.outputPath("tracker-actions.png"), fullPage: true });
  expect(app.errors).toEqual([]);
});
