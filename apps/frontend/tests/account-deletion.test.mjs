import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const load = (source) =>
  import(
    pathToFileURL(path.join(process.env.RADA_MODULE_BUILD, source.replace(/\.ts$/, ".mjs"))).href
  );
const deletion = await load("packages/native-runtime/src/deletion-client.ts");
const view = await load("packages/ui-native/src/deletion-view.ts");
const { ApiError } = await load("packages/api-client/src/client.ts");

const fixedNow = () => new Date("2026-11-25T08:00:00Z");

test("the confirm stage says what deletion does before anything is sent", () => {
  assert.deepEqual(view.deletionView(null, "idle"), { kind: "offer", action: "Delete my account" });
  const confirm = view.deletionView(null, "confirming");
  assert.equal(confirm.kind, "confirm");
  assert.equal(confirm.busy, false);
  assert.equal(confirm.lines.length, 3);
  assert.match(confirm.lines[0], /signed out/);
  assert.match(confirm.lines[1], /30 days/);
  assert.match(confirm.lines[2], /kept as the law requires/);
  assert.equal(view.deletionView(null, "sending").busy, true);
});

test("an open request shows when it was asked for and when it will be finished", async () => {
  const demo = deletion.createDemoAccountDeletion(fixedNow);
  const { request } = await demo.request();
  const shown = view.deletionView(request, "idle");
  assert.equal(shown.kind, "requested");
  assert.equal(
    shown.text,
    "Deletion requested on 25 November 2026. We will finish by 25 December 2026.",
  );
  assert.equal(view.deletionView(request, "confirming").kind, "requested");
});

test("asking twice keeps the one open request", async () => {
  const demo = deletion.createDemoAccountDeletion(fixedNow);
  assert.equal(await demo.current(), null);
  const first = await demo.request("  moving on  ");
  const second = await demo.request();
  assert.equal(first.created, true);
  assert.equal(first.request.reason, "moving on");
  assert.equal(second.created, false);
  assert.deepEqual(second.request, first.request);
  assert.deepEqual(await demo.current(), first.request);
});

test("a blank reason is left out of the request body", () => {
  assert.deepEqual(deletion.deletionBody("   "), {});
  assert.deepEqual(deletion.deletionBody(undefined), {});
  assert.deepEqual(deletion.deletionBody(" sold the car "), { reason: "sold the car" });
});

test("the request posts to the caller's own deletion request", async () => {
  const calls = [];
  const http = {
    async request(pathname, schema, init) {
      calls.push({ pathname, init });

      return schema.parse({
        request: {
          id: "00000000-0000-4000-8000-000000000001",
          status: "open",
          reason: null,
          requested_at: "2026-11-25T08:00:00Z",
          due_by: "2026-12-25T08:00:00Z",
        },
        created: true,
      });
    },
  };
  const opened = await deletion.createAccountDeletion(http).request(" ");
  assert.equal(opened.created, true);
  assert.deepEqual(calls, [
    { pathname: "/me/deletion-request", init: { method: "POST", body: {} } },
  ]);
});

test("a refused step-up never sends the deletion request", async () => {
  let posted = 0;
  const target = {
    current: async () => null,
    request: async () => {
      posted += 1;

      return { request: null, created: true };
    },
  };
  const refused = async () => {
    throw new ApiError(403, "step_up_required");
  };
  await assert.rejects(deletion.requestAfterStepUp(refused, target), (error) => {
    assert.equal(error.status, 403);
    assert.equal(error.code, "step_up_required");

    return true;
  });
  assert.equal(posted, 0);
  await deletion.requestAfterStepUp(async () => undefined, target);
  assert.equal(posted, 1);
});
