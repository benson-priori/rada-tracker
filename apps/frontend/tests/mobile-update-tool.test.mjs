import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { mobileUpdate } from "../tooling/mobile-update.mjs";
import {
  APPS,
  bundleGaps,
  exportEnv,
  installedDrift,
  readRequest,
  Refusal,
  releaseEnv,
  UsageError,
} from "../tooling/mobile-update-rules.mjs";

const root = process.env.RADA_SOURCE_ROOT;
const { readPinPolicy } = await import(
  pathToFileURL(
    path.join(process.env.RADA_MODULE_BUILD, "packages/native-runtime/src/pin-policy.mjs"),
  ).href
);
const NATIVE = "a".repeat(40);
const OTHER_NATIVE = "b".repeat(40);
const pin = (letter) => `${letter.repeat(43)}=`;
const release = {
  EXPO_PUBLIC_API_BASE_URL: "https://api.example.test",
  EXPO_PUBLIC_API_PINS: `${pin("A")},${pin("B")}`,
  EXPO_PUBLIC_API_PIN_EXPIRY: "2027-11-30",
};
const build = (number, runtime, createdAt) => ({
  appVersion: "1.0.0",
  appBuildVersion: String(number),
  runtime: { version: runtime },
  createdAt,
});
const update = (group, fields = {}) => ({
  group,
  message: `"${group}"`,
  runtimeVersion: NATIVE,
  platforms: "android",
  isRollBackToEmbedded: false,
  ...fields,
});

function desk({ answers: given = {}, ...replaced } = {}) {
  const lines = [];
  const eas = [];
  const answers = {
    "build:list": [build(11, NATIVE, "2026-12-20"), build(10, "1.0.0", "2026-12-16")],
    "update:list": { currentPage: [] },
    update: [{ id: "3f9c21ab-1", group: "new-group", runtimeVersion: NATIVE }],
    "update:rollback": [],
    "update:roll-back-to-embedded": [],
    ...given,
  };
  const tools = {
    print: (line) => lines.push(line),
    now: () => Date.parse("2026-12-20"),
    pinPolicy: async (env) =>
      readPinPolicy(
        env.EXPO_PUBLIC_API_BASE_URL,
        { pins: env.EXPO_PUBLIC_API_PINS, expiry: env.EXPO_PUBLIC_API_PIN_EXPIRY },
        false,
      ),
    easConfig: () => ({ build: { production: { channel: "production", env: release } } }),
    git: (command) => (command === "status" ? "" : "  priori/main\n"),
    drift: () => [],
    eas: (directory, args) => {
      eas.push(args);

      return answers[args[0]];
    },
    runtime: () => NATIVE,
    bundle: () => ({ output: "/built", code: Buffer.from(Object.values(release).join("\0")) }),
    ...replaced,
  };

  return {
    lines,
    changes: () => eas.filter(([name]) => !name.endsWith(":list")),
    run: (line) => mobileUpdate([...line.split(" "), "--message", "Fix the trip list"], tools),
  };
}
const PUBLISH = "publish --app owner --platform android";
const ROLLBACK = "rollback --app owner --platform android";

test("publishing is a rehearsal until --yes, and says where the update goes", async () => {
  const { lines, changes, run } = desk();

  await run(PUBLISH);
  assert.deepEqual(changes(), []);
  const said = lines.join("\n");
  for (const part of [
    "Rada owner app",
    "Platform: android",
    "Channel:  production",
    `Runtime:  ${NATIVE}`,
    "Reaches builds: 1.0.0 (11)",
    "need the store: 1.0.0 (10)",
    "Rehearsal only",
  ]) {
    assert.ok(said.includes(part), part);
  }
});

test("publishing sends the checked bundle itself, not one Expo builds without the pins", async () => {
  const { lines, changes, run } = desk();

  await run(`${PUBLISH} --yes`);
  const [args, ...more] = changes();
  assert.equal(more.length, 0);
  assert.ok(args.includes("--skip-bundler"));
  assert.equal(args[args.indexOf("--input-dir") + 1], "/built");
  assert.equal(args[args.indexOf("--channel") + 1], "production");
  assert.equal(args[args.indexOf("--platform") + 1], "android");
  assert.equal(args[args.indexOf("--message") + 1], "Fix the trip list");
  assert.ok(lines.some((line) => line.includes("Update 3F9C21AB")));
  assert.ok(lines.some((line) => line.includes("--group new-group")));
});

const refusals = {
  "the newest build has another native side": [
    { answers: { "build:list": [build(11, OTHER_NATIVE, "2026-12-20")] } },
    /native side here differs from build 1\.0\.0 \(11\)/,
  ],
  "every build is from before fingerprints": [
    { answers: { "build:list": [build(10, "1.0.0", "2026-12-16")] } },
    /native side here differs/,
  ],
  "the runtime is an app version, even where a build has the same one": [
    { runtime: () => "1.0.0", answers: { "build:list": [build(10, "1.0.0", "2026-12-16")] } },
    /not a fingerprint/,
  ],
  "there is no build": [{ answers: { "build:list": [] } }, /No finished store build/],
  "files are not committed": [
    { git: (command) => (command === "status" ? " M app.json\n" : "  priori/main\n") },
    /not committed: app\.json/,
  ],
  "the commit is not on main": [{ git: () => "" }, /not on main/],
  "installed packages are not the lockfile's": [{ drift: () => ["expo"] }, /npm ci/],
  "the pins have expired": [
    { now: () => Date.parse("2028-01-01") },
    /pins in eas\.json have expired/,
  ],
  "the bundle lost a pin": [
    {
      bundle: () => ({
        output: "/built",
        code: Buffer.from(`https://api.example.test ${pin("A")} 2027-11-30`),
      }),
    },
    /does not carry certificate pin 2/,
  ],
};
for (const [when, [overrides, reason]] of Object.entries(refusals)) {
  test(`publishing is refused when ${when}, even with --yes`, async () => {
    const { changes, run } = desk(overrides);

    await assert.rejects(run(`${PUBLISH} --yes`), (error) => {
      assert.ok(error instanceof Refusal);
      assert.match(error.message, reason);

      return true;
    });
    assert.deepEqual(changes(), []);
  });
}

test("an older build can be updated from its own code by naming it", async () => {
  const builds = [build(12, OTHER_NATIVE, "2026-12-25"), build(11, NATIVE, "2026-12-20")];
  const { changes, run } = desk({ answers: { "build:list": builds } });

  await assert.rejects(run(`${PUBLISH} --yes`), /differs from build 1\.0\.0 \(12\)/);
  await run(`${PUBLISH} --build 11 --yes`);
  assert.equal(changes().length, 1);
});

test("an update Expo files under another runtime is reported at once", async () => {
  const { run } = desk({
    answers: { update: [{ id: "3f9c21ab-1", group: "g", runtimeVersion: OTHER_NATIVE }] },
  });

  await assert.rejects(run(`${PUBLISH} --yes`), /Take it back now/);
});

test("a rollback goes to the update before, on that platform and runtime only", async () => {
  const currentPage = [
    update("iphone", { platforms: "ios" }),
    update("bad"),
    update("older-build", { runtimeVersion: OTHER_NATIVE }),
    update("good"),
  ];
  const { lines, changes, run } = desk({ answers: { "update:list": { currentPage } } });

  await run(ROLLBACK);
  assert.deepEqual(changes(), []);
  assert.ok(lines.includes('Takes back: "bad", group bad'));
  assert.ok(lines.includes('Phones get: "good", group good'));
  await run(`${ROLLBACK} --yes`);
  assert.deepEqual(changes()[0].slice(0, 4), ["update:rollback", "bad", "--platform", "android"]);
});

test("a first update is taken back to the store version, and --to-store always goes there", async () => {
  const first = desk({ answers: { "update:list": { currentPage: [update("bad")] } } });
  await first.run(`${ROLLBACK} --yes`);
  assert.equal(first.changes()[0][0], "update:roll-back-to-embedded");
  assert.ok(first.changes()[0].includes(NATIVE));
  assert.ok(first.lines.includes("Phones get: the version they installed from the store"));

  const again = desk({
    answers: { "update:list": { currentPage: [update("good-again"), update("bad")] } },
  });
  await again.run(`${ROLLBACK} --to-store --yes`);
  assert.equal(again.changes()[0][0], "update:roll-back-to-embedded");
});

test("a rollback is refused with nothing to take back, or for an update that is not the newest", async () => {
  const cases = [
    [[], "", /No android update to take back/],
    [[update("store", { isRollBackToEmbedded: true })], "", /already sends phones back/],
    [[update("new"), update("old")], " --group old", /Only the newest/],
    [[update("new")], " --group missing", /No android update has the group/],
  ];
  for (const [currentPage, extra, reason] of cases) {
    const { changes, run } = desk({ answers: { "update:list": { currentPage } } });
    await assert.rejects(run(`${ROLLBACK}${extra} --yes`), reason);
    assert.deepEqual(changes(), []);
  }
});

test("a request must name a known app, platform, channel and reason", () => {
  for (const line of [
    "",
    "send --app owner",
    "publish --app driver --platform ios --message x",
    "publish --app owner --platform web --message x",
    "publish --app owner --platform ios --channel development --message x",
    "publish --app owner --platform ios",
    "publish --app owner --platform ios --message --yes",
    "publish --app owner --platform ios --force x --message x",
  ]) {
    assert.throws(() => readRequest(line.split(" ")), UsageError, line);
  }
});

test("a stray setting on this computer never reaches the bundle", () => {
  const env = exportEnv(
    { PATH: "/bin", EXPO_PUBLIC_API_BASE_URL: "https://wrong.test", EXPO_PUBLIC_EXTRA: "1" },
    release,
  );

  assert.deepEqual(env, { PATH: "/bin", ...release, EXPO_NO_DOTENV: "1" });
});

test("packages installed at another version than the lockfile's are named", () => {
  const lock = { packages: { "node_modules/expo": { version: "58.0.21" }, "packages/x": {} } };
  const installed = (version) => ({
    packages: { "node_modules/expo": { version }, "node_modules/@rada/x": { link: true } },
  });

  assert.deepEqual(installedDrift(lock, installed("58.0.21")), []);
  assert.deepEqual(installedDrift(lock, installed("58.0.20")), ["expo"]);
});

test("both apps' store profiles hold settings the app itself accepts, one profile to a channel", () => {
  for (const { directory } of Object.values(APPS)) {
    const config = JSON.parse(fs.readFileSync(path.join(root, directory, "eas.json"), "utf8"));
    for (const channel of ["production", "preview"]) {
      const env = releaseEnv(config, channel);
      const policy = readPinPolicy(
        env.EXPO_PUBLIC_API_BASE_URL,
        { pins: env.EXPO_PUBLIC_API_PINS, expiry: env.EXPO_PUBLIC_API_PIN_EXPIRY },
        false,
      );
      assert.ok(policy.pins.length >= 2, `${directory} ${channel}`);
      assert.equal(
        bundleGaps(Buffer.from("no settings"), env, policy).length,
        policy.pins.length + 2,
      );
    }
  }
  assert.throws(() => releaseEnv({ build: {} }, "production"), Refusal);
  assert.throws(
    () => releaseEnv({ build: { production: { channel: "production", env: {} } } }, "production"),
    /no EXPO_PUBLIC_API_BASE_URL/,
  );
});
