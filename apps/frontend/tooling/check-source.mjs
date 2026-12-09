import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { filesUnder, parse, toPosix, walk } from "./ast.mjs";
const root = toPosix(path.resolve(path.dirname(fileURLToPath(import.meta.url)), ".."));
const relative = (file) => toPosix(path.relative(root, file));
const files = filesUnder(root).filter(
  (file) => /\.(?:[cm]?ts|tsx|[cm]?js)$/.test(file) && !file.endsWith(".d.ts"),
);
const packages = filesUnder(root)
  .filter((file) => file.endsWith("/package.json"))
  .map((file) => ({
    directory: path.dirname(file),
    manifest: JSON.parse(fs.readFileSync(file, "utf8")),
  }));
const byName = new Map(packages.map((item) => [item.manifest.name, item]));
const parsed = new Map();
const errors = [];
const features = new Set(fs.readdirSync(path.join(root, "features")));
const ownerOf = (file) =>
  packages
    .filter((item) => file.startsWith(`${item.directory}/`))
    .sort((a, b) => b.directory.length - a.directory.length)[0];

function resolveLocal(from, value) {
  let target;
  if (value.startsWith(".")) {
    target = path.resolve(path.dirname(from), value);
  } else if (value.startsWith("@rada/")) {
    const [scope, name, ...subpath] = value.split("/");
    const pkg = byName.get(`${scope}/${name}`);
    if (!pkg) {
      return null;
    }
    const route = subpath.length ? `./${subpath.join("/")}` : ".";
    const exported = pkg.manifest.exports?.[route];
    if (typeof exported !== "string") {
      return null;
    }
    target = path.join(pkg.directory, exported);
  } else {
    return undefined;
  }

  return (
    [
      target,
      `${target}.ts`,
      `${target}.tsx`,
      `${target}.mjs`,
      `${target}.js`,
      `${target}.json`,
      path.join(target, "index.ts"),
      path.join(target, "index.tsx"),
    ]
      .map(toPosix)
      .find((candidate) => fs.existsSync(candidate) && fs.statSync(candidate).isFile()) ?? null
  );
}
for (const file of files) {
  try {
    parsed.set(file, parse(fs.readFileSync(file, "utf8"), file));
  } catch (error) {
    errors.push(`${relative(file)}: ${error.message}`);
  }
}
const exportCache = new Map();

function exportedNames(file, visiting = new Set()) {
  if (file.endsWith(".json")) {
    return new Set(["default"]);
  }
  if (visiting.has(file)) {
    return new Set();
  }
  if (exportCache.has(file)) {
    return exportCache.get(file);
  }
  const names = new Set();
  const ast = parsed.get(file);
  if (!ast) {
    return names;
  }
  const seen = new Set([...visiting, file]);
  for (const node of (ast.program ?? ast).body) {
    if (node.type === "ExportDefaultDeclaration") {
      names.add("default");
    }
    if (node.type === "ExportAllDeclaration") {
      const target = resolveLocal(file, node.source.value);
      if (target) {
        for (const name of exportedNames(target, seen)) {
          if (name !== "default") {
            names.add(name);
          }
        }
      }
    }
    if (node.type !== "ExportNamedDeclaration") {
      continue;
    }
    for (const specifier of node.specifiers ?? []) {
      names.add(specifier.exported.name ?? specifier.exported.value);
    }
    if (node.declaration?.id?.name) {
      names.add(node.declaration.id.name);
    }
    for (const declaration of node.declaration?.declarations ?? []) {
      if (declaration.id.type === "Identifier") {
        names.add(declaration.id.name);
      }
    }
  }
  exportCache.set(file, names);

  return names;
}
for (const [file, ast] of parsed) {
  const pkg = ownerOf(file);
  const feature = relative(file).match(/^features\/([^/]+)\//)?.[1];
  walk(ast, (node) => {
    if (node.type === "JSXAttribute" && node.name?.name === "dangerouslySetInnerHTML") {
      errors.push(`${relative(file)}: unsafe HTML injection sink`);
    }
    if (
      node.type === "Identifier" &&
      ["localStorage", "sessionStorage"].includes(node.name) &&
      !file.includes("/tooling/") &&
      !file.includes("/tests/")
    ) {
      errors.push(`${relative(file)}: browser credential/cache storage is forbidden`);
    }
    if (
      (node.type === "CallExpression" && node.callee?.name === "eval") ||
      (node.type === "NewExpression" && node.callee?.name === "Function")
    ) {
      errors.push(`${relative(file)}: dynamic code execution is forbidden`);
    }
    if (
      !["ImportDeclaration", "ExportNamedDeclaration", "ExportAllDeclaration"].includes(
        node.type,
      ) ||
      !node.source
    ) {
      return;
    }
    const value = node.source.value;
    if (typeof value !== "string") {
      return;
    }
    const resolved = resolveLocal(file, value);
    if (resolved === null) {
      errors.push(`${relative(file)}: unresolved local import ${value}`);
    }
    if (resolved && node.type === "ImportDeclaration") {
      const names = exportedNames(resolved);
      for (const specifier of node.specifiers) {
        const imported =
          specifier.type === "ImportDefaultSpecifier"
            ? "default"
            : specifier.type === "ImportSpecifier"
              ? (specifier.imported.name ?? specifier.imported.value)
              : null;
        if (imported && !names.has(imported)) {
          errors.push(`${relative(file)}: ${value} does not export ${imported}`);
        }
      }
    }
    if (!value.startsWith(".") && !value.startsWith("node:")) {
      const name = value.startsWith("@")
        ? value.split("/").slice(0, 2).join("/")
        : value.split("/")[0];
      const manifest = pkg?.manifest;
      if (
        manifest &&
        ![manifest.dependencies, manifest.devDependencies, manifest.peerDependencies].some(
          (items) => items?.[name],
        )
      ) {
        errors.push(`${relative(file)}: undeclared dependency ${name}`);
      }
    }
    const targetPath = resolved ? relative(resolved) : "";
    if (feature && targetPath.startsWith("apps/")) {
      errors.push(`${relative(file)}: features cannot depend on app hosts`);
    }
    if (relative(file).startsWith("packages/") && /^(features|apps)\//.test(targetPath)) {
      errors.push(`${relative(file)}: shared packages cannot depend on features or app hosts`);
    }
    const targetFeature = value.startsWith("@rada/")
      ? value.split("/")[1]
      : resolved
        ? relative(resolved).match(/^features\/([^/]+)\//)?.[1]
        : undefined;
    if (feature && targetFeature && features.has(targetFeature) && feature !== targetFeature) {
      errors.push(`${relative(file)}: cross-feature dependency on ${targetFeature}`);
    }
    if (
      value.startsWith("@rada/") &&
      features.has(value.split("/")[1]) &&
      value.split("/").length > 2
    ) {
      errors.push(`${relative(file)}: feature internals must use the public entry point`);
    }
    if (
      file.includes("/src/domain/") &&
      (value.includes("infrastructure") ||
        value.includes("application") ||
        ["react", "react-native", "next", "@rada/api-client"].includes(value))
    ) {
      errors.push(`${relative(file)}: domain depends on an outer layer`);
    }
    if (
      file.includes("/src/application/") &&
      (value.includes("infrastructure") || value === "@rada/api-client")
    ) {
      errors.push(`${relative(file)}: application depends on infrastructure`);
    }
  });
}
for (const [file, ast] of parsed) {
  if (!/^apps\/web\/[^/]+\/src\/app\/(?:.+\/)?page\.tsx$/.test(relative(file))) {
    continue;
  }
  const rendersPerRequest = ast.program.body.some(
    (node) =>
      node.type === "ExportNamedDeclaration" &&
      node.declaration?.declarations?.some(
        (declaration) =>
          declaration.id.name === "dynamic" && declaration.init?.value === "force-dynamic",
      ),
  );
  if (!rendersPerRequest) {
    errors.push(
      `${relative(file)}: a web page must export dynamic = "force-dynamic"; a prerendered page has no CSP nonce, so its scripts never run`,
    );
  }
}
if (errors.length) {
  console.error(errors.join("\n"));
  process.exitCode = 1;
} else {
  console.log(
    `Source syntax, imports, boundaries and prohibited sinks checked: ${files.length} files.`,
  );
}
