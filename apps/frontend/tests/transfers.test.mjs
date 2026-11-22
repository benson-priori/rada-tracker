import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const load = (source) =>
  import(
    pathToFileURL(path.join(process.env.RADA_MODULE_BUILD, source.replace(/\.ts$/, ".mjs"))).href
  );

const { transferStatusWords, transferIsClosed, transferIsOpen, TRANSFER_STATUSES } = await load(
  "features/tenancy/src/domain/transfer.ts",
);

test("status words read plainly for each step", () => {
  const words = Object.fromEntries(
    TRANSFER_STATUSES.map((status) => [status, transferStatusWords({ status, expired: false })]),
  );
  assert.equal(words.started, "Waiting for the new owner and the Rada office");
  assert.equal(words.accepted, "New owner accepted, waiting for the Rada office");
  assert.equal(words.confirmed, "Rada office confirmed, waiting for the new owner");
  assert.equal(words.completed, "Done");
  assert.equal(words.cancelled, "Cancelled");
});

test("an expired transfer reads as expired whatever step it reached", () => {
  for (const status of TRANSFER_STATUSES) {
    assert.equal(transferStatusWords({ status, expired: true }), "Expired");
  }
});

test("closed vs open covers expiry, completion and cancellation", () => {
  assert.equal(transferIsOpen({ status: "started", expired: false }), true);
  assert.equal(transferIsOpen({ status: "accepted", expired: false }), true);
  assert.equal(transferIsOpen({ status: "confirmed", expired: false }), true);
  assert.equal(transferIsClosed({ status: "started", expired: true }), true);
  assert.equal(transferIsClosed({ status: "completed", expired: false }), true);
  assert.equal(transferIsClosed({ status: "cancelled", expired: false }), true);
  assert.equal(transferIsOpen({ status: "completed", expired: false }), false);
});
