import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const run = promisify(execFile);

async function runtimeOf(app, platform, builderEnv = {}) {
  const { stdout } = await run(
    process.execPath,
    [
      path.join(root, "node_modules/expo-updates/bin/cli.js"),
      "runtimeversion:resolve",
      "--platform",
      platform,
      "--workflow",
      "managed",
    ],
    {
      cwd: path.join(root, "apps/mobile", app),
      env: { ...process.env, ...builderEnv },
      maxBuffer: 64 * 1024 * 1024,
    },
  );

  return JSON.parse(stdout);
}

test("the owner app gets the same runtime here and on Expo's builders, which add the keys", async (t) => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "rada-builder-"));
  t.after(() => fs.rmSync(folder, { recursive: true }));
  const servicesFile = path.join(folder, "google-services.json");
  fs.writeFileSync(servicesFile, "{}");
  const builderEnv = {
    GOOGLE_MAPS_IOS_API_KEY: "test-ios",
    GOOGLE_MAPS_ANDROID_API_KEY: "test-android",
    GOOGLE_SERVICES_JSON: servicesFile,
  };

  for (const platform of ["android", "ios"]) {
    const [here, builder] = await Promise.all([
      runtimeOf("owner", platform),
      runtimeOf("owner", platform, builderEnv),
    ]);
    assert.match(here.runtimeVersion, /^[0-9a-f]{40}$/);
    assert.equal(builder.runtimeVersion, here.runtimeVersion, platform);
  }
});

test("a native module the app adds or drops changes its runtime", async () => {
  const native = {
    owner: ["expo-location", "react-native-svg", "react-native-maps"],
    technicians: ["expo-camera", "react-native-ssl-public-key-pinning"],
  };
  for (const [app, modules] of Object.entries(native)) {
    const { runtimeVersion, fingerprintSources } = await runtimeOf(app, "android");
    assert.match(runtimeVersion, /^[0-9a-f]{40}$/);
    const hashed = fingerprintSources.filter((source) => source.hash);
    for (const name of modules) {
      assert.ok(
        hashed.some((source) => JSON.stringify(source).includes(`node_modules/${name}/`)),
        `${app}: ${name}`,
      );
    }
  }
});
