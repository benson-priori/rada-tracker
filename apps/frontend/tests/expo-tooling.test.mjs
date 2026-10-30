import assert from "node:assert/strict";
import { readFileSync, realpathSync } from "node:fs";
import { createRequire } from "node:module";
import test from "node:test";

const require = createRequire(import.meta.url);
const expoRequire = createRequire(require.resolve("expo/package.json"));
const cliRequire = createRequire(expoRequire.resolve("@expo/cli/package.json"));
const { z } = cliRequire("zod");
const { PluginSchema, DevToolsPluginOutputSchema } = cliRequire(
  "./build/src/start/server/DevToolsPlugin.schema.js",
);
const { createMCPDevToolsExtensionSchema } = cliRequire(
  "./build/src/start/server/createMCPDevToolsExtensionSchema.js",
);

test("native hosts, navigation and shared controls resolve one SDK-compatible safe-area module", () => {
  const paths = [
    "../apps/mobile/owner/package.json",
    "../apps/mobile/technicians/package.json",
    "../packages/ui-native/package.json",
  ];
  const roots = paths.map((path) => createRequire(new URL(path, import.meta.url)));
  roots.push(createRequire(require.resolve("@react-navigation/elements/package.json")));
  const resolved = roots.map((root) =>
    realpathSync(root.resolve("react-native-safe-area-context/package.json")),
  );
  assert.equal(new Set(resolved).size, 1, "Duplicate native module copies must not enter the apps");
  const actual = JSON.parse(readFileSync(resolved[0], "utf8")).version;
  const expected = expoRequire("./bundledNativeModules.json")["react-native-safe-area-context"];
  assert.ok(
    cliRequire("semver").satisfies(actual, expected),
    `${actual} must satisfy the SDK's ${expected}`,
  );
});

const plugin = {
  packageName: "rada-test-plugin",
  packageRoot: "/test/plugin",
  cliExtensions: {
    description: "Test commands",
    entryPoint: "commands.cjs",
    commands: [
      {
        name: "inspect",
        title: "Inspect a device",
        environments: ["cli", "mcp"],
        parameters: [
          { name: "device", type: "text" },
          { name: "limit", type: "number" },
          { name: "confirm", type: "confirm" },
        ],
      },
    ],
  },
};

test("Expo CLI resolves the application's patched Zod 4 instance", () => {
  assert.equal(cliRequire.resolve("zod"), require.resolve("zod"));
  assert.equal(z.core.version.major, 4);
});

test("oversized bounded collections fail before validating their elements", () => {
  let visits = 0;
  const element = z.string().superRefine(() => {
    visits += 1;
  });
  assert.equal(z.array(element).max(1).safeParse(["a", "b"]).success, false);
  assert.equal(
    z
      .set(element)
      .max(1)
      .safeParse(new Set(["a", "b"])).success,
    false,
  );
  assert.equal(visits, 0);
});

test("Expo plugin metadata accepts valid commands and rejects invalid inputs", () => {
  assert.equal(PluginSchema.safeParse(plugin).success, true);
  assert.equal(PluginSchema.safeParse({ ...plugin, packageName: "" }).success, false);
  const invalid = structuredClone(plugin);
  invalid.cliExtensions.commands[0].environments = ["unknown"];
  assert.equal(PluginSchema.safeParse(invalid).success, false);
});

test("Expo's generated MCP schema preserves enum, parameter types and strict keys", () => {
  const schema = createMCPDevToolsExtensionSchema(plugin);
  assert.equal(
    schema.safeParse({ command: "inspect", device: "device-1", limit: 10, confirm: true }).success,
    true,
  );
  for (const input of [
    { command: "unknown" },
    { command: "inspect", limit: "10" },
    { command: "inspect", confirm: "yes" },
    { command: "inspect", unexpected: true },
    {},
  ]) {
    assert.equal(schema.safeParse(input).success, false);
  }
});

test("Expo plugin output retains text and media validation", () => {
  assert.equal(
    DevToolsPluginOutputSchema.safeParse([
      { type: "text", text: "ready", level: "info" },
      { type: "image", url: "https://example.invalid/device.png" },
      { type: "audio", url: "https://example.invalid/event.wav" },
    ]).success,
    true,
  );
  assert.equal(
    DevToolsPluginOutputSchema.safeParse([{ type: "text", text: "ready", level: "unknown" }])
      .success,
    false,
  );
  assert.equal(
    DevToolsPluginOutputSchema.safeParse([{ type: "image", url: "invalid" }]).success,
    false,
  );
});
