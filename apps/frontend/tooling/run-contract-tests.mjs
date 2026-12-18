import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { createRequire, stripTypeScriptTypes } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { filesUnder, parse, walk } from "./ast.mjs";
const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const target = path.join(root, ".local-verification/modules");
const packages = filesUnder(root).filter((file) => file.endsWith("/package.json"));
const workspaces = new Map(
  packages.map((file) => {
    const manifest = JSON.parse(fs.readFileSync(file, "utf8"));

    return [
      manifest.name,
      {
        manifest,
        directory: path.dirname(file),
      },
    ];
  }),
);
fs.mkdirSync(target, {
  recursive: true,
});

const zodPath = require.resolve("zod");
const zod = require(zodPath).z;
if (zod?.core?.version?.major !== 4) {
  throw new Error("Schema verification requires real Zod 4.");
}
fs.writeFileSync(
  path.join(target, "zod.mjs"),
  `import { createRequire } from "node:module";\nconst require = createRequire(import.meta.url);\nconst { z } = require(${JSON.stringify(zodPath)});\nexport { z };\n`,
);
console.log(`Contract tests use Zod ${Object.values(zod.core.version).join(".")}.`);
const outputFor = (source) =>
  path.join(target, path.relative(root, source).replace(/\.(ts|json)$/, ".mjs"));
const compiled = new Set();

function resolveSource(source, specifier) {
  let candidate;
  if (specifier.startsWith(".")) {
    candidate = path.resolve(path.dirname(source), specifier);
  } else {
    const [scope, name, ...rest] = specifier.split("/");
    const pkg = workspaces.get(`${scope}/${name}`);
    if (!pkg) {
      throw new Error(`Unexpected external test dependency: ${specifier}`);
    }
    const key = rest.length ? `./${rest.join("/")}` : ".";
    candidate = path.join(pkg.directory, pkg.manifest.exports[key]);
  }
  const file = [candidate, `${candidate}.ts`, path.join(candidate, "index.ts")].find(
    (value) => fs.existsSync(value) && fs.statSync(value).isFile(),
  );
  if (!file) {
    throw new Error(`Cannot resolve ${specifier} from ${source}`);
  }

  return file;
}

function compile(source) {
  const output = outputFor(source);
  if (compiled.has(source)) {
    return output;
  }
  compiled.add(source);
  fs.mkdirSync(path.dirname(output), {
    recursive: true,
  });
  if (source.endsWith(".json")) {
    fs.writeFileSync(
      output,
      `export default ${JSON.stringify(JSON.parse(fs.readFileSync(source, "utf8")))};\n`,
    );

    return output;
  }
  let code = stripTypeScriptTypes(fs.readFileSync(source, "utf8"), {
    mode: "transform",
  });
  const edits = [];
  walk(parse(code, source), (node) => {
    if (
      !["ImportDeclaration", "ExportNamedDeclaration", "ExportAllDeclaration"].includes(
        node.type,
      ) ||
      !node.source
    ) {
      return;
    }
    const specifier = node.source.value;
    if (specifier.startsWith("node:")) {
      return;
    }
    const imported =
      specifier === "zod"
        ? path.join(target, "zod.mjs")
        : compile(resolveSource(source, specifier));
    let relative = path.relative(path.dirname(output), imported).split(path.sep).join("/");
    if (!relative.startsWith(".")) {
      relative = `./${relative}`;
    }
    edits.push({
      start: node.source.start,
      end: node.source.end,
      value: JSON.stringify(relative),
    });
  });
  for (const edit of edits.sort((a, b) => b.start - a.start)) {
    code = code.slice(0, edit.start) + edit.value + code.slice(edit.end);
  }
  fs.writeFileSync(output, code);

  return output;
}
for (const entry of [
  "apps/web/owner/src/services.ts",
  "apps/web/office/src/services.ts",
  "packages/demo-data/src/index.ts",
  "packages/native-runtime/src/scope.ts",
  "packages/access/src/index.ts",
  "packages/native-runtime/src/restore.ts",
  "packages/observability/src/index.ts",
  "packages/ui-web/src/chart-data.ts",
  "packages/ui-web/src/map-data.ts",
  "packages/ui-native/src/paging.ts",
  "packages/ui-native/src/map-region.ts",
  "packages/ui-native/src/deletion-view.ts",
  "packages/native-runtime/src/deletion-client.ts",
  "packages/api-client/src/client.ts",
  "packages/api-client/src/polling.ts",
  "packages/api-client/src/session.ts",
  "packages/native-runtime/src/refresh.ts",
  "packages/native-runtime/src/update-flow.ts",
  "packages/native-runtime/src/restart-holds.ts",
  "packages/native-runtime/src/built-config.ts",
  "packages/native-runtime/src/pin-policy.ts",
  "apps/mobile/owner/src/map/refresh.ts",
  "apps/mobile/owner/src/map/area.ts",
  "apps/mobile/owner/src/map/area-start.ts",
  "apps/mobile/owner/src/map/name-place.ts",
  "apps/mobile/owner/src/map/follow.ts",
  "apps/mobile/owner/src/map/routes.ts",
  "apps/mobile/owner/src/map/layers.ts",
  "apps/mobile/owner/src/map/bus-looks.ts",
  "apps/mobile/owner/src/map/empty-note.ts",
  "packages/design-tokens/src/index.ts",
  "apps/mobile/owner/src/fleet/empty.ts",
  "apps/mobile/owner/src/alerts/copy.ts",
  "apps/mobile/owner/src/vehicle/flags.ts",
  ...fs.readdirSync(path.join(root, "features")).map((name) => `features/${name}/src/index.ts`),
]) {
  compile(path.join(root, entry));
}
const result = spawnSync(
  process.execPath,
  [
    "--test",
    "--test-isolation=none",
    path.join(root, "tests/contracts.test.mjs"),
    path.join(root, "tests/owner-tracking.test.mjs"),
    path.join(root, "tests/account-deletion.test.mjs"),
    path.join(root, "tests/app-updates.test.mjs"),
    path.join(root, "tests/mobile-update-tool.test.mjs"),
  ],
  {
    stdio: "inherit",
    env: {
      ...process.env,
      RADA_MODULE_BUILD: target,
      RADA_SOURCE_ROOT: root,
    },
  },
);
process.exitCode = result.status ?? 1;
