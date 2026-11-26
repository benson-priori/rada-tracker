// Generates packages/contracts/src/generated/api.ts from the backend's OpenAPI document, the one API contract.
// The document is written by `radactl api openapi` in apps/api. Run with --check to fail on drift.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = path.join(root, "packages/api-client/openapi.json");
const target = path.join(root, "packages/contracts/src/generated/api.ts");
const handWritten = path.join(root, "packages/contracts/src");
const METHODS = ["get", "post", "put", "delete", "patch"];

const document = JSON.parse(fs.readFileSync(source, "utf8"));
const schemas = document.components?.schemas ?? {};

const refName = (ref) => {
  const match = /^#\/components\/schemas\/([A-Za-z][A-Za-z0-9_]*)$/.exec(ref);
  if (!match || !schemas[match[1]]) {
    throw new Error(`Unresolvable reference ${ref}`);
  }

  return match[1];
};
const refsOf = (node, found = new Set()) => {
  if (Array.isArray(node)) {
    for (const item of node) {
      refsOf(item, found);
    }
  } else if (node && typeof node === "object") {
    if (typeof node.$ref === "string") {
      found.add(refName(node.$ref));
    }
    for (const value of Object.values(node)) {
      refsOf(value, found);
    }
  }

  return found;
};

// Request shapes refuse unknown fields; response shapes strip them, so a newer API adding a field does not break
// a deployed client.
const requestNames = new Set();
const markRequest = (name) => {
  if (requestNames.has(name)) {
    return;
  }
  requestNames.add(name);
  for (const child of refsOf(schemas[name])) {
    markRequest(child);
  }
};
for (const operations of Object.values(document.paths)) {
  for (const method of METHODS) {
    const body = operations[method]?.requestBody;
    if (body) {
      for (const name of refsOf(body)) {
        markRequest(name);
      }
    }
  }
}

const literal = (value) => JSON.stringify(value);

function zod(node, { strict, coerce = false }) {
  if (node.$ref) {
    return `${refName(node.$ref)}Schema`;
  }
  if (node.anyOf) {
    const variants = node.anyOf.filter((item) => item.type !== "null");
    const nullable = variants.length < node.anyOf.length;
    const inner =
      variants.length === 1
        ? zod(variants[0], { strict, coerce })
        : `z.union([${variants.map((item) => zod(item, { strict, coerce })).join(", ")}])`;

    return nullable && !coerce ? `${inner}.nullable()` : inner;
  }
  if (node.oneOf) {
    const variants = node.oneOf.map((item) => zod(item, { strict, coerce })).join(", ");

    return node.discriminator
      ? `z.discriminatedUnion(${literal(node.discriminator.propertyName)}, [${variants}])`
      : `z.union([${variants}])`;
  }
  if (node.const !== undefined) {
    return `z.literal(${literal(node.const)})`;
  }
  if (node.enum) {
    return `z.enum([${node.enum.map(literal).join(", ")}])`;
  }
  const bounds = (min, max) =>
    `${min === undefined ? "" : `.min(${min})`}${max === undefined ? "" : `.max(${max})`}`;
  switch (node.type) {
    case "string": {
      if (node.format === "uuid") {
        return "z.guid()";
      }
      if (node.format === "date-time") {
        return "z.iso.datetime({ offset: true })";
      }
      if (node.format === "date") {
        return "z.iso.date()";
      }
      if (node.format && node.format !== "email") {
        throw new Error(`Unsupported string format ${node.format}`);
      }
      const base = node.format === "email" ? "z.email()" : "z.string()";
      const pattern =
        node.pattern === undefined ? "" : `.regex(new RegExp(${literal(node.pattern)}))`;

      return `${base}${bounds(node.minLength, node.maxLength)}${pattern}`;
    }
    case "integer":
      return `${coerce ? "z.coerce.number().int()" : "z.int()"}${bounds(node.minimum, node.maximum)}`;
    case "number":
      return `${coerce ? "z.coerce.number()" : "z.number()"}${bounds(node.minimum, node.maximum)}`;
    case "boolean":
      return coerce ? "z.stringbool()" : "z.boolean()";
    case "array":
      return `z.array(${zod(node.items, { strict })})${bounds(node.minItems, node.maxItems)}`;
    case "object": {
      if (!node.properties) {
        if (node.additionalProperties && typeof node.additionalProperties === "object") {
          return `z.record(z.string(), ${zod(node.additionalProperties, { strict })})`;
        }
        if (node.additionalProperties === true) {
          return "z.record(z.string(), z.unknown())";
        }

        return strict ? "z.strictObject({})" : "z.object({})";
      }
      const required = new Set(node.required ?? []);
      const fields = Object.keys(node.properties)
        .sort()
        .map((key) => {
          const value = zod(node.properties[key], { strict });

          return `  ${/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(key) ? key : literal(key)}: ${required.has(key) ? value : `${value}.optional()`},`;
        });

      return `${strict ? "z.strictObject" : "z.object"}({\n${fields.join("\n")}\n})`;
    }
    default:
      throw new Error(`Unsupported schema ${literal(node).slice(0, 200)}`);
  }
}

// Zod schemas are values, so each is declared after the schemas it references.
const ordered = [];
const visiting = new Set();
const visit = (name) => {
  if (ordered.includes(name)) {
    return;
  }
  if (visiting.has(name)) {
    throw new Error(`Recursive schema ${name} needs z.lazy, which the generator does not emit`);
  }
  visiting.add(name);
  for (const child of [...refsOf(schemas[name])].sort()) {
    visit(child);
  }
  visiting.delete(name);
  ordered.push(name);
};
for (const name of Object.keys(schemas).sort()) {
  visit(name);
}

const responseName = (response) => {
  const content = response?.content ?? {};
  const json = content["application/json"]?.schema;
  if (json) {
    return json.$ref ? refName(json.$ref) : null;
  }
  const [type] = Object.keys(content);

  return type ? { content: type } : null;
};
const routes = [];
const queries = [];
for (const routePath of Object.keys(document.paths).sort()) {
  for (const method of METHODS) {
    const operation = document.paths[routePath][method];
    if (!operation) {
      continue;
    }
    const parameters = operation.parameters ?? [];
    const query = parameters.filter((item) => item.in === "query");
    const body = operation.requestBody?.content?.["application/json"]?.schema;
    const responses = Object.fromEntries(
      Object.keys(operation.responses)
        .sort()
        .map((status) => [status, responseName(operation.responses[status])]),
    );
    routes.push({
      operationId: operation.operationId,
      method: method.toUpperCase(),
      path: routePath,
      pathParams: parameters.filter((item) => item.in === "path").map((item) => item.name),
      query: query.map((item) => item.name),
      body: body ? refName(body.$ref) : null,
      responses,
    });
    if (query.length) {
      const fields = query.map(
        (item) =>
          `    ${item.name}: ${zod(item.schema, { strict: true, coerce: true })}${item.required ? "" : ".optional()"},`,
      );
      queries.push(`  ${operation.operationId}: z.strictObject({\n${fields.join("\n")}\n  }),`);
    }
  }
}

const exported = (name) => [`${name}Schema`, name];
const taken = new Map();
for (const file of fs.readdirSync(handWritten).filter((file) => file.endsWith(".ts"))) {
  const text = fs.readFileSync(path.join(handWritten, file), "utf8");
  for (const match of text.matchAll(
    /^export (?:const|type|interface|function|class) ([A-Za-z0-9_]+)/gm,
  )) {
    taken.set(match[1], file);
  }
}
for (const name of ordered.flatMap(exported)) {
  if (taken.has(name)) {
    throw new Error(
      `${name} is generated from openapi.json and also declared in contracts/src/${taken.get(name)}; use the generated one`,
    );
  }
}

const lines = [
  "// Generated by tooling/generate-api.mjs from packages/api-client/openapi.json. Do not edit.",
  "// Regenerate after `radactl api openapi`: npm run contracts:generate.",
  'import { z } from "zod";',
  "",
];
for (const name of ordered) {
  const strict = requestNames.has(name);
  lines.push(
    `export const ${name}Schema = ${zod(schemas[name], { strict })};`,
    `export type ${name} = z.infer<typeof ${name}Schema>;`,
    "",
  );
}
lines.push(
  "/** Query parameters per operation, as the browser sends them: strings, coerced and bounded. */",
  "export const apiQueries = {",
  ...queries,
  "} as const;",
  "",
);
lines.push(
  "/** Every route the API serves, by operationId; a binding the frontend uses must be one of these. */",
  `export const apiRoutes = ${JSON.stringify(routes, null, 2)} as const;`,
  "export type ApiRoute = (typeof apiRoutes)[number];",
  "",
);
const output = lines.join("\n");

if (process.argv.includes("--check")) {
  const current = fs.existsSync(target) ? fs.readFileSync(target, "utf8") : "";
  if (current !== output) {
    console.error(
      "packages/contracts/src/generated/api.ts is stale against openapi.json. Run npm run contracts:generate.",
    );
    process.exitCode = 1;
  } else {
    console.log(
      `Generated API contract matches openapi.json: ${ordered.length} schemas, ${routes.length} operations.`,
    );
  }
} else {
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, output);
  console.log(
    `Generated ${ordered.length} schemas and ${routes.length} operations from openapi.json.`,
  );
}
