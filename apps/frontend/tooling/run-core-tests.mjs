import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const target = path.join(root, ".local-verification/core");
fs.mkdirSync(target, {
  recursive: true,
});
const modules = {
  client: "packages/api-client/src/client.ts",
  serverClock: "packages/api-client/src/server-clock.ts",
  session: "packages/api-client/src/session.ts",
  errors: "packages/contracts/src/errors.ts",
  images: "packages/api-client/src/images.ts",
  format: "packages/format/src/index.ts",
  days: "packages/format/src/days.ts",
  guards: "packages/web-bff/src/guards.ts",
  csp: "packages/web-bff/src/csp.ts",
  mapStyle: "packages/web-bff/src/map-style.ts",
  mapData: "packages/ui-web/src/map-data.ts",
  bffConfig: "packages/web-bff/src/config.ts",
  tripCover: "features/trips/src/domain/cover.ts",
  noise: "features/trips/src/domain/noise.ts",
  norms: "features/trips/src/domain/norms.ts",
  tripJourney: "features/trips/src/domain/journey.ts",
  audit: "features/audit/src/domain/models.ts",
  reports: "features/reports/src/domain/models.ts",
  alertRules: "features/alerts/src/domain/alert-rules.ts",
  tokens: "packages/design-tokens/src/index.ts",
  ownerAuthRules: "apps/mobile/owner/src/auth/rules.ts",
  ownerKeptNavigation: "apps/mobile/owner/src/navigation/kept-state.ts",
  nativeRestore: "packages/native-runtime/src/restore.ts",
};
for (const [name, source] of Object.entries(modules)) {
  let code = stripTypeScriptTypes(fs.readFileSync(path.join(root, source), "utf8"), {
    mode: "transform",
  });
  code = code
    .replaceAll('"@rada/contracts/errors"', '"./errors.mjs"')
    .replaceAll('"@rada/api-client"', '"./client.mjs"')
    .replaceAll('"./client"', '"./client.mjs"')
    .replaceAll('"./server-clock"', '"./serverClock.mjs"')
    .replaceAll('"./guards"', '"./guards.mjs"')
    .replaceAll('"./csp"', '"./csp.mjs"')
    .replaceAll('"./days"', '"./days.mjs"');
  fs.writeFileSync(path.join(target, `${name}.mjs`), code);
}
const result = spawnSync(
  process.execPath,
  [
    "--test",
    "--test-isolation=none",
    path.join(root, "tests/core.test.mjs"),
    path.join(root, "tests/days.test.mjs"),
    path.join(root, "tests/downloads.test.mjs"),
    path.join(root, "tests/owner-shell.test.mjs"),
  ],
  {
    stdio: "inherit",
    env: {
      ...process.env,
      RADA_CORE_BUILD: target,
    },
  },
);
process.exitCode = result.status ?? 1;
