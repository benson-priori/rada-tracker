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

test("the office deletion queue pages by cursor and checks the request id before sending", async () => {
  const { createOfficeServices } = await load("apps/web/office/src/services.ts");
  const calls = [];
  const id = "00000000-0000-4000-8000-000000000a01";
  const cursor = { requested_at: "2026-11-20T08:00:00Z", id };
  const page = {
    items: [
      {
        id,
        user_id: "00000000-0000-4000-8000-000000000a02",
        kind: "owner_user",
        name: "Asha",
        phone: "+254700000000",
        email: null,
        reason: null,
        requested_at: cursor.requested_at,
        due_by: "2026-12-20T08:00:00Z",
      },
    ],
    next: cursor,
  };
  const decided = { id, status: "declined", decided_at: "2026-11-25T08:00:00Z" };
  const office = createOfficeServices({
    async request(path, decoder, request) {
      calls.push({ path, request });

      return decoder.parse(path === "/staff/deletion-requests" ? page : decided);
    },
  });
  assert.equal((await office.deletions.list(null)).next.id, id);
  assert.deepEqual(calls.at(-1), { path: "/staff/deletion-requests", request: {} });
  await office.deletions.list(cursor);
  assert.deepEqual(calls.at(-1).request.query, {
    after_requested_at: cursor.requested_at,
    after_id: id,
  });
  assert.equal((await office.deletions.decline(id, "  asked by mistake  ")).status, "declined");
  assert.deepEqual(calls.at(-1), {
    path: `/staff/deletion-requests/${id}/decline`,
    request: { method: "POST", body: { reason: "asked by mistake" } },
  });
  await office.deletions.complete(id);
  assert.deepEqual(calls.at(-1), {
    path: `/staff/deletion-requests/${id}/complete`,
    request: { method: "POST" },
  });
  const made = calls.length;
  assert.throws(() => office.deletions.complete("../other"));
  assert.throws(() => office.deletions.decline(id, "   "));
  assert.throws(() => office.deletions.decline(id, "x".repeat(201)));
  assert.throws(() => office.deletions.list({ requested_at: "yesterday", id }));
  assert.equal(calls.length, made, "nothing is sent for a bad id, reason or cursor");
});
