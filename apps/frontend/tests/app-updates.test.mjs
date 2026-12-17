import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const root = process.env.RADA_SOURCE_ROOT;
const load = (source) =>
  import(
    pathToFileURL(path.join(process.env.RADA_MODULE_BUILD, source.replace(/\.ts$/, ".mjs"))).href
  );
const source = (file) => fs.readFileSync(path.join(root, file), "utf8");
const { UpdateFlow, LOOK_AGAIN_AFTER_MS, runningUpdateText } = await load(
  "packages/native-runtime/src/update-flow.ts",
);
const { RestartHolds } = await load("packages/native-runtime/src/restart-holds.ts");
const { builtWithMapsKey } = await load("packages/native-runtime/src/built-config.ts");
const { SessionManager } = await load("packages/api-client/src/session.ts");
const { AreaStart } = await load("apps/mobile/owner/src/map/area-start.ts");

function phone(overrides = {}) {
  const calls = [];
  const clock = { now: 0 };
  const holds = new RestartHolds();
  const flow = new UpdateFlow({
    enabled: true,
    check: async () => {
      calls.push("check");

      return true;
    },
    download: async () => void calls.push("download"),
    restart: async () => void calls.push("restart"),
    held: () => holds.held,
    settle: () => holds.settle(),
    now: () => clock.now,
    ...overrides,
  });

  return { calls, clock, holds, flow };
}

test("an app left open looks for an update at most once an hour, and the start counts as a look", async () => {
  const { calls, clock, flow } = phone();

  await flow.look();
  clock.now = LOOK_AGAIN_AFTER_MS - 1;
  await flow.look();
  assert.deepEqual(calls, []);
  clock.now = LOOK_AGAIN_AFTER_MS;
  await flow.look();
  await flow.look();
  assert.deepEqual(calls, ["check", "download"]);
});

test("looking downloads an update and never restarts into it", async () => {
  const { calls, clock, flow } = phone();

  clock.now = LOOK_AGAIN_AFTER_MS;
  await flow.look();
  assert.ok(!calls.includes("restart"));
});

test("a phone already up to date downloads nothing", async () => {
  const { calls, clock, flow } = phone({ check: async () => false });

  clock.now = LOOK_AGAIN_AFTER_MS;
  await flow.look();
  assert.deepEqual(calls, []);
});

test("a failed look is quiet and the next one tries again", async () => {
  let offline = true;
  const { calls, clock, flow } = phone({
    check: async () => {
      if (offline) {
        throw new Error("No connection");
      }

      return true;
    },
  });

  clock.now = LOOK_AGAIN_AFTER_MS;
  await assert.doesNotReject(flow.look());
  offline = false;
  clock.now *= 2;
  await flow.look();
  assert.deepEqual(calls, ["download"]);
});

test("a slow look does not start a second one", async () => {
  let checks = 0;
  let answer = () => undefined;
  const { clock, flow } = phone({
    check: () => {
      checks += 1;

      return new Promise((resolve) => {
        answer = () => resolve(false);
      });
    },
  });

  clock.now = LOOK_AGAIN_AFTER_MS;
  const first = flow.look();
  clock.now *= 3;
  await flow.look();
  answer();
  await first;
  assert.equal(checks, 1);
});

test("development builds never look", async () => {
  const { calls, clock, flow } = phone({ enabled: false });

  clock.now = LOOK_AGAIN_AFTER_MS;
  await flow.look();
  assert.deepEqual(calls, []);
});

test("nothing restarts the app while work is held, and the same tap works once it is released", async () => {
  const { calls, holds, flow } = phone();
  const releaseForm = holds.take();
  const releaseJob = holds.take();

  assert.equal(await flow.restart(), "held");
  releaseForm();
  releaseForm();
  assert.equal(await flow.restart(), "held");
  releaseJob();
  assert.equal(await flow.restart(), "restarting");
  assert.deepEqual(calls, ["restart"]);
});

test("a hold with a condition lasts as long as the condition does", () => {
  const holds = new RestartHolds();
  const queue = ["unsent"];
  holds.take(() => queue.length > 0);

  assert.equal(holds.held, true);
  queue.pop();
  assert.equal(holds.held, false);
});

test("a half named stretch holds a restart until it is finished or two hours pass", () => {
  const starts = new AreaStart();

  assert.equal(starts.waiting(0), false);
  starts.keep("one", { lat: -1, lon: 36 }, 0);
  assert.equal(starts.waiting(7_199_999), true);
  assert.equal(starts.waiting(7_200_000), false);
  starts.keep("one", { lat: -1, lon: 36 }, 0);
  starts.forget();
  assert.equal(starts.waiting(1), false);
});

test("a restart that fails says so and can be tried again, and two taps restart once", async () => {
  let restarts = 0;
  const { flow } = phone({
    restart: async () => {
      restarts += 1;
      if (restarts === 1) {
        throw new Error("Could not reload");
      }
    },
  });

  assert.equal(await flow.restart(), "failed");
  assert.deepEqual(await Promise.all([flow.restart(), flow.restart()]), [
    "restarting",
    "restarting",
  ]);
  assert.equal(restarts, 2);
});

test("a restart waits for a sign-in renewal to be stored, so it never signs the person out", async () => {
  const pair = (name) => ({
    session_id: "s",
    kind: "mobile",
    refresh_token: name,
    expires_in: 900,
  });
  let stored = { version: 1, pair: pair("old"), accessExpiresAt: 0 };
  let answer = () => undefined;
  const manager = new SessionManager(
    {
      read: async () => stored,
      write: async (next) => {
        stored = next;
      },
      clear: async () => {
        stored = null;
      },
    },
    {
      request: () =>
        new Promise((resolve) => {
          answer = () => resolve(pair("new"));
        }),
    },
    {
      pair: { parse: (value) => value },
      session: { safeParse: (data) => ({ success: true, data }) },
    },
    () => 0,
  );
  const { calls, holds, flow } = phone({
    restart: async () => void calls.push(`restart with ${stored.pair.refresh_token}`),
  });
  const release = holds.before(() => manager.settled());
  const renewing = manager.headers();
  await new Promise((resolve) => setImmediate(resolve));

  const restarted = flow.restart();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(calls, []);
  answer();
  await Promise.all([renewing, restarted]);
  assert.deepEqual(calls, ["restart with new"]);
  release();
  await holds.settle();
});

test("work that starts while a restart waits still stops it", async () => {
  const { calls, holds, flow } = phone();
  holds.before(async () => void holds.take());

  assert.equal(await flow.restart(), "held");
  assert.deepEqual(calls, []);
});

test("the line read out to support names the running update, or says there is none", () => {
  const when = (at) => at.toISOString().slice(0, 10);
  const id = "3f9c21ab-0000-4000-8000-000000000000";
  const madeAt = new Date("2026-12-17T09:00:00Z");

  assert.equal(
    runningUpdateText({ fromStore: false, id, madeAt }, when),
    "Update 3F9C21AB, 2026-12-17",
  );
  assert.equal(runningUpdateText({ fromStore: false, id, madeAt: null }, when), "Update 3F9C21AB");
  assert.equal(
    runningUpdateText({ fromStore: true, id, madeAt }, when),
    "No update since it was installed",
  );
  assert.equal(runningUpdateText({ fromStore: true, id: null, madeAt: null }, when), null);
});

test("the Maps key is read from the installed app on both platforms", () => {
  const built = { extra: { googleMaps: { ios: false, android: true } } };

  assert.equal(builtWithMapsKey(JSON.stringify(built), "android"), true);
  assert.equal(builtWithMapsKey(built, "android"), true);
  assert.equal(builtWithMapsKey(built, "ios"), false);
  assert.equal(builtWithMapsKey(built, "web"), false);
  assert.equal(builtWithMapsKey("not json", "android"), false);
  assert.equal(builtWithMapsKey(undefined, "android"), false);
});

test("only the update flow can restart the app, and every screen with unsaved work holds it off", () => {
  const files = ["apps/mobile", "packages", "features"].flatMap((folder) =>
    fs
      .readdirSync(path.join(root, folder), { recursive: true })
      .map((file) => `${folder}/${file.replaceAll("\\", "/")}`)
      .filter((file) => /\.tsx?$/.test(file) && !file.includes("node_modules")),
  );
  const restarting = files.filter((file) => /\breload(App)?Async\b/.test(source(file)));
  assert.deepEqual(restarting, ["packages/native-runtime/src/updates.ts"]);

  const typing = files.filter((file) => /<TextInput\b/.test(source(file)));
  const searchOnly = ["apps/mobile/owner/src/fleet/index.tsx", "packages/ui-native/src/list.tsx"];
  const heldByItsScreen = {
    "apps/mobile/owner/src/map/name-area-parts.tsx":
      "apps/mobile/owner/src/map/name-area-screen.tsx",
  };
  for (const file of typing.filter((name) => !searchOnly.includes(name))) {
    assert.match(source(heldByItsScreen[file] ?? file), /useRestartHold\(/, file);
  }
  assert.match(source("packages/native-runtime/src/query.ts"), /restartHolds\.take\(\)/);
});

test("both apps start on what they have, check in the background and match updates by native side", () => {
  for (const app of ["owner", "technicians"]) {
    const { expo } = JSON.parse(source(`apps/mobile/${app}/app.json`));
    assert.deepEqual(expo.runtimeVersion, { policy: "fingerprint" }, app);
    assert.equal(expo.updates.checkAutomatically, "ON_LOAD", app);
    assert.equal(expo.updates.fallbackToCacheTimeout, 0, app);
  }
});
