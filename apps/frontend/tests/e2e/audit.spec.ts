import { expect, test } from "@playwright/test";

import { Workspace } from "./workspace";

test("the office audit log shows free-form details as text and injects no markup", async ({
  page,
}) => {
  const app = new Workspace(page, "office");
  const markup = '<img src="x" onerror="window.auditInjected = true">';
  app.audit = [
    {
      id: 7,
      at: "2026-10-29T08:00:00Z",
      actor: null,
      tenant: null,
      what: "staff.note_set",
      meta: { note: markup },
    },
  ];
  await app.open("/audit");
  const row = page.getByRole("row").filter({ hasText: "staff · note set" });
  await expect(row).toContainText(`note: ${markup}`);
  await expect(row).toContainText("Rada system");
  await expect(page.locator('img[src="x"]')).toHaveCount(0);
  expect(await page.evaluate(() => "auditInjected" in window)).toBe(false);
  expect(app.errors).toEqual([]);
});
