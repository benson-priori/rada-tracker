import { randomUUID } from "node:crypto";

import { expect, type Page, test } from "@playwright/test";

import { GoalWorld } from "./goal-world";

const IMEI = "356307042441013";
const PLATE = "KDM 295M";
const FLEET = "Githurai Line";
const ALERT = "A trip with no M-Pesa collected";
const TERMINI = [
  { name: "Githurai 45", lat: "-1.2045", lon: "36.9131" },
  { name: "Odeon", lat: "-1.2833", lon: "36.8262" },
] as const;
const [OUT, BACK] = TERMINI;

function nav(page: Page, name: string) {
  return page
    .getByRole("navigation", { name: "Main", exact: true })
    .getByRole("link", { name, exact: true });
}

test("a password-only office user signs in without the code step", async ({ page }) => {
  const world = new GoalWorld();
  world.passwordOnly = true;

  await world.attach(page, "office", "/customers");
  await page.getByLabel("Staff email").fill("office@example.invalid");
  await page.getByLabel("Password", { exact: true }).fill(randomUUID());
  await page.getByRole("button", { name: "Continue", exact: true }).click();

  await expect(page.getByRole("button", { name: "Onboard customer", exact: true })).toBeVisible();
  await expect(page.getByLabel("Six digit code")).toHaveCount(0);
  expect(world.writes).toEqual(["office POST /auth/staff/login"]);
  expect(world.unknown).toEqual([]);
  expect(world.errors).toEqual([]);
});

test("an office user whose access token ran out stays signed in", async ({ page }) => {
  const world = new GoalWorld();
  world.signedIn.office = true;
  world.accessExpired = true;

  await world.attach(page, "office", "/customers");

  await expect(page.getByRole("button", { name: "Onboard customer", exact: true })).toBeVisible();
  await expect(page.getByLabel("Staff email")).toHaveCount(0);
  expect(world.writes).toEqual(["office POST /auth/refresh"]);
  expect(world.unknown).toEqual([]);
  expect(world.errors).toEqual([]);
});

test("office onboards a fleet and assigns it a tracker; its owner links it, publishes two termini and sees the trips each way", async ({
  page,
}, info) => {
  test.setTimeout(180_000);
  const world = new GoalWorld();

  await world.attach(page, "office", "/customers");
  await page.getByLabel("Staff email").fill("office@example.invalid");
  await page.getByLabel("Password", { exact: true }).fill(randomUUID());
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByLabel("Six digit code").fill("123456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();

  await page.getByRole("button", { name: "Onboard customer", exact: true }).click();
  const onboarding = page.getByRole("dialog");
  await onboarding.getByLabel("Owner's full name").fill("Wanjiru Kamau");
  await onboarding.getByLabel("Mobile number").fill("0712 000 111");
  await onboarding.getByLabel("Email").fill("wanjiru@example.invalid");
  await onboarding.getByRole("button", { name: "Create owner and continue", exact: true }).click();
  await onboarding.getByLabel("Business type").selectOption("sacco");
  await onboarding.getByLabel("Fleet name").fill(FLEET);
  await onboarding.getByRole("button", { name: "Create fleet", exact: true }).click();
  await expect(onboarding.getByText("Onboarding complete.")).toBeVisible();
  await onboarding.getByRole("button", { name: "Done", exact: true }).click();
  await expect(
    page.getByRole("button", { name: `Wanjiru Kamau, ${FLEET}`, exact: true }),
  ).toBeVisible();

  await nav(page, "Devices").click();
  await page.getByRole("button", { name: "Add tracker", exact: true }).click();
  const stock = page.getByRole("dialog", { name: "Add a tracker to stock" });
  await stock.getByLabel("IMEI").fill(IMEI);
  await stock.getByLabel("Model").fill("FMB140");
  await stock.getByRole("button", { name: "Add to stock", exact: true }).click();
  const tracker = page.getByRole("dialog", { name: `Tracker ${IMEI}` });
  await tracker.getByRole("button", { name: "Mark commissioned", exact: true }).click();
  await tracker.getByRole("button", { name: "Confirm commissioned", exact: true }).click();
  await expect(
    tracker
      .locator("dl div", { has: page.locator("dt", { hasText: /^Commissioned$/ }) })
      .locator("dd"),
  ).not.toHaveText("Not available");
  const fleet = tracker.getByRole("region", { name: "Fleet" });
  await fleet.getByRole("button", { name: "Assign to a fleet", exact: true }).click();
  await fleet.getByRole("combobox", { name: "Fleet", exact: true }).selectOption({ label: FLEET });
  await expect(fleet.getByText(`joins ${FLEET}'s inventory`, { exact: false })).toBeVisible();
  await fleet.getByRole("button", { name: "Confirm assignment", exact: true }).click();
  await expect(tracker.getByText("assigned", { exact: true })).toBeVisible();
  await expect(fleet).toBeHidden();
  await page.screenshot({ path: info.outputPath("goal-office.png"), fullPage: true });

  const owner = await page.context().newPage();
  await world.attach(owner, "owner", "/fleet");
  await owner.getByLabel("Email address").fill("not-an-email");
  await owner.getByRole("button", { name: "Send code", exact: true }).click();
  await expect(owner.getByText("Enter a valid email address.")).toBeVisible();
  await owner.getByLabel("Email address").fill("other@example.invalid");
  await owner.getByRole("button", { name: "Send code", exact: true }).click();
  await expect(
    owner.getByText("If other@example.invalid is registered", { exact: false }),
  ).toBeVisible();
  await owner.getByRole("button", { name: "Change email", exact: true }).click();
  await owner.getByLabel("Email address").fill("wanjiru@example.invalid");
  await owner.getByRole("button", { name: "Send code", exact: true }).click();
  await owner.getByLabel("Six digit code").fill("123456");
  await owner.getByRole("button", { name: "Sign in", exact: true }).click();

  await owner.getByRole("button", { name: "Add vehicle", exact: true }).click();
  const add = owner.getByRole("dialog", { name: "Add a vehicle" });
  await add.getByLabel("Vehicle plate (like KDM 295M)").fill(PLATE);
  await add.getByRole("button", { name: "Add vehicle", exact: true }).click();
  const vehicle = owner.getByRole("dialog", { name: PLATE });
  const link = vehicle.getByRole("region", { name: "Tracker" });
  await link.getByLabel("Tracker IMEI").fill(IMEI);
  await link.getByRole("button", { name: "Link tracker", exact: true }).click();
  await link.getByRole("button", { name: "Confirm link", exact: true }).click();
  await link.getByLabel("Code from your email").fill("123456");
  await link.getByRole("button", { name: "Verify and continue", exact: true }).click();
  await expect(vehicle.getByText(IMEI, { exact: true })).toBeVisible();
  await owner.keyboard.press("Escape");

  await nav(owner, "Zones").click();
  await owner.getByRole("button", { name: "Edit zones", exact: true }).click();
  for (const terminus of TERMINI) {
    await owner.getByRole("button", { name: "Add a zone", exact: true }).click();
    const form = owner.getByRole("form", { name: "Zone" });
    await form.getByLabel("Name").fill(terminus.name);
    await form.getByLabel("Latitude").fill(terminus.lat);
    await form.getByLabel("Longitude").fill(terminus.lon);
    await form.getByLabel("Radius in metres").fill("250");
    await form.getByLabel("Terminus").check();
    await form.getByRole("button", { name: "Add zone", exact: true }).click();
    await expect(owner.getByRole("button", { name: terminus.name, exact: true })).toBeVisible();
  }
  await owner.getByRole("button", { name: "Publish draft", exact: true }).click();
  const publish = owner.getByRole("dialog", { name: "Publish version 1" });
  await expect(publish.getByText(`Termini: ${OUT.name}, ${BACK.name}.`)).toBeVisible();
  await publish.getByRole("button", { name: "Publish version 1", exact: true }).click();
  await expect(owner.getByText("Version 1 is live with 2 zones.", { exact: false })).toBeVisible();
  await expect(owner.getByRole("button", { name: "Edit zones", exact: true })).toBeVisible();
  await expect(owner.getByRole("cell", { name: BACK.name, exact: true })).toBeVisible();

  world.feed();
  await nav(owner, "Overview").click();
  await expect(
    owner.getByRole("region", { name: "Live map of your vehicles and zones" }),
  ).toBeVisible();
  const position = owner.getByRole("row").filter({ hasText: PLATE });
  await expect(position).toContainText(OUT.name);
  await expect(position).toContainText("Moving");
  await expect(owner.locator(".live-trip-row").filter({ hasText: PLATE })).toContainText(OUT.name);
  await expect(owner.locator(".alert-row").filter({ hasText: ALERT })).toContainText(PLATE);
  await owner.screenshot({ path: info.outputPath("goal-overview.png"), fullPage: true });

  await nav(owner, "Trips").click();
  const runOut = owner.getByRole("row").filter({ hasText: `${OUT.name} → ${BACK.name}` });
  const runBack = owner.getByRole("row").filter({ hasText: `${BACK.name} → ${OUT.name}` });
  await expect(runOut).toHaveCount(1);
  await expect(runBack).toHaveCount(1);
  await expect(runOut).toContainText("Completed");
  await expect(runBack).toContainText("Completed");
  await runBack.getByRole("button", { name: PLATE, exact: true }).click();
  await expect(
    owner.getByRole("dialog").getByText(`${BACK.name} → ${OUT.name}`, { exact: true }),
  ).toBeVisible();
  await owner.keyboard.press("Escape");

  await nav(owner, "Alerts").click();
  await expect(owner.getByRole("row").filter({ hasText: ALERT })).toContainText(PLATE);
  await owner.screenshot({ path: info.outputPath("goal-alerts.png"), fullPage: true });

  const tracked = expect.stringMatching(/^owner PUT \/fleet\/vehicles\/[0-9a-f-]{36}\/tracker$/);
  expect(world.writes).toEqual([
    "office POST /auth/staff/login",
    "office POST /auth/staff/totp",
    "office POST /staff/users",
    "office POST /staff/fleets",
    "office POST /staff/devices",
    `office POST /staff/devices/${IMEI}/commissioned`,
    `office POST /staff/devices/${IMEI}/assign`,
    "owner POST /auth/otp/send",
    "owner POST /auth/otp/send",
    "owner POST /auth/otp/verify",
    "owner POST /fleet/vehicles",
    tracked,
    "owner POST /auth/step-up/send",
    "owner POST /auth/step-up",
    tracked,
    "owner POST /fleet/zones/draft",
    "owner POST /fleet/zones/draft/zones",
    "owner POST /fleet/zones/draft/zones",
    "owner POST /fleet/zones/draft/publish",
  ]);
  expect(world.unknown).toEqual([]);
  expect(world.errors).toEqual([]);
});
