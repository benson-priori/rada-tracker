import assert from "node:assert/strict";
import test from "node:test";

const { addDays, canStepBack, canStepForward, onDay, spanDays, spanEnding, spanLabel, stepSpan } =
  await import("../.local-verification/core/days.mjs");

const bounds = { first: "2026-10-17", today: "2026-12-16" };

test("days are counted across months and years", () => {
  assert.equal(addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(addDays("2026-11-01", -1), "2026-10-31");
  assert.equal(spanDays({ from: "2026-10-17", to: "2026-12-16" }), 61);
});

test("one day steps back past a week, to the earliest entry and no further", () => {
  let span = { from: bounds.today, to: bounds.today };
  let steps = 0;
  while (canStepBack(span, bounds)) {
    span = stepSpan(span, -1, bounds);
    steps += 1;
  }
  assert.equal(steps, 60);
  assert.deepEqual(span, { from: bounds.first, to: bounds.first });
  assert.deepEqual(stepSpan(span, -1, bounds), span);
});

test("a range moves one day at a time, its length kept, and never into the future", () => {
  const week = spanEnding(bounds.today, 7, bounds);
  assert.deepEqual(week, { from: "2026-12-10", to: "2026-12-16" });
  const before = stepSpan(week, -1, bounds);
  assert.deepEqual(before, { from: "2026-12-09", to: "2026-12-15" });
  assert.deepEqual(stepSpan(before, 1, bounds), week);
  assert.equal(canStepForward(week, bounds), false);
  assert.deepEqual(stepSpan(week, 1, bounds), week);
});

test("a range stops at the earliest entry", () => {
  const first = { from: "2026-10-17", to: "2026-10-23" };
  assert.deepEqual(stepSpan({ from: "2026-10-18", to: "2026-10-24" }, -1, bounds), first);
  assert.deepEqual(stepSpan(first, -1, bounds), first);
  assert.deepEqual(spanEnding(bounds.today, 400, bounds), {
    from: bounds.first,
    to: bounds.today,
  });
});

test("an unknown earliest entry does not block going back", () => {
  const open = { first: null, today: bounds.today };
  const day = { from: "2026-01-01", to: "2026-01-01" };
  assert.equal(canStepBack(day, open), true);
  assert.deepEqual(stepSpan(day, -1, open), { from: "2025-12-31", to: "2025-12-31" });
});

test("a day is named against today", () => {
  assert.equal(onDay("2026-12-16", bounds.today), "today");
  assert.equal(onDay("2026-12-15", bounds.today), "yesterday");
  assert.equal(onDay("2026-12-14", bounds.today), "on Mon, 14 Dec 2026");
});

test("a span is labelled by its day, or by both its ends", () => {
  const label = (from, to) => spanLabel({ from, to }, bounds.today);
  assert.equal(label("2026-12-16", "2026-12-16"), "Today · Wed, 16 Dec 2026");
  assert.equal(label("2026-12-15", "2026-12-15"), "Yesterday · Tue, 15 Dec 2026");
  assert.equal(label("2026-12-14", "2026-12-14"), "Mon, 14 Dec 2026");
  assert.equal(label("2026-12-10", "2026-12-16"), "Thu, 10 Dec 2026 – Wed, 16 Dec 2026");
});
