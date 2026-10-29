import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import test from "node:test";

import { ESLint } from "eslint";

const eslint = new ESLint();

async function ruleIds(source) {
  const [result] = await eslint.lintText(source, { filePath: "tooling/quality-fixture.mjs" });

  return new Set(result.messages.map((message) => message.ruleId));
}

test("the quality gate refuses dynamic code execution", async () => {
  const errors = await ruleIds('eval("userInput");');
  assert.ok(errors.has("no-eval"));
});

test("the quality gate enforces import order", async () => {
  const errors = await ruleIds('import z from "z";\nimport a from "a";\nconsole.log(z, a);');
  assert.ok(errors.has("simple-import-sort/imports"));
});

test("the quality gate requires a blank line before a return", async () => {
  const errors = await ruleIds("export function read() {\n  const value = 1;\n  return value;\n}");
  assert.ok(errors.has("padding-line-between-statements"));
});

test("the quality gate requires braces", async () => {
  const errors = await ruleIds('if (process.argv.length > 2) console.log("ready");');
  assert.ok(errors.has("curly"));
});

test("shared packages cannot import a business feature", () => {
  const probe = "packages/format/src/architecture-probe.ts";
  fs.writeFileSync(probe, 'export { createFleetGateway } from "@rada/fleet";\n', { flag: "wx" });
  try {
    const childEnvironment = { ...process.env };
    delete childEnvironment.NODE_TEST_CONTEXT;
    const result = spawnSync(process.execPath, ["tooling/check-source.mjs"], {
      encoding: "utf8",
      env: childEnvironment,
    });
    assert.equal(result.status, 1);
    assert.match(result.stderr, /shared packages cannot depend on features or app hosts/);
  } finally {
    fs.unlinkSync(probe);
  }
});
