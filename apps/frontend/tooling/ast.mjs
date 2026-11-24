import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
const require = createRequire(import.meta.url);
const parser = require("@babel/parser");

export function parse(source, filename) {
  return parser.parse(source, {
    sourceType: "unambiguous",
    plugins: ["typescript", "jsx"],
    sourceFilename: filename,
  });
}

/** Paths are POSIX on every platform, so checks that match "/src/domain/" hold on Windows too. */
export const toPosix = (value) => value.split(path.sep).join("/");

export function filesUnder(directory) {
  return fs
    .readdirSync(directory, {
      withFileTypes: true,
    })
    .flatMap((entry) => {
      if (
        ["node_modules", ".next", ".expo", ".git", ".local-verification", "dist"].includes(
          entry.name,
        )
      ) {
        return [];
      }
      const target = toPosix(path.join(directory, entry.name));

      return entry.isDirectory() ? filesUnder(target) : [target];
    });
}

export function walk(node, visit) {
  if (!node || typeof node !== "object") {
    return;
  }
  if (typeof node.type === "string") {
    visit(node);
  }
  for (const [key, value] of Object.entries(node)) {
    if (["loc", "extra", "comments", "tokens"].includes(key)) {
      continue;
    }
    if (Array.isArray(value)) {
      for (const item of value) {
        walk(item, visit);
      }
    } else if (value && typeof value === "object") {
      walk(value, visit);
    }
  }
}
